"""Reviewer (A52), verifier (A44) and security agent (A46) look at one exact release (Mission 47, PROPOSED ADR-0080; migration 0129).

* ``keep``    the program that offers a release hands over its changed files word for word, the results of its fixed checks, its kinds and its makers.
* ``look``    the three agents, one after the other, each with its own identity, run and prompt. Fixed rules first; a release that breaks one costs no request.
* ``rows``    what they said, in the form ``core.release_reviews.Review`` has: the release lane judges it (``release_gate.judge_reviews``).

They only read. A yes that names no evidence, a fixed check that failed or did not run, a doubt, a missing answer: never a pass, and the database refuses it too.
What an agent answered stays for this release. That it could not look (no model, no budget) is no answer: it is shown, and it is tried again.
Whether the three of them take the place of a person is not decided here: that needs part 1 of the amendment (``core.amendments``), and T19, T47 and T50
stay with people until then.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import ai_governance as AG
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin
from brain_nexus.core.contracts import Scope
from brain_nexus.core.release_review_money import MOST, Purse

LOG = logging.getLogger("brain_nexus.release_reviews")
ROLES = {"reviewer": ("A52", "O52"), "verifier": ("A44", "C042"), "security": ("A46", "O46")}
WHO = {k: f"agent:{r}@release-{k}" for k, (r, _c) in ROLES.items()}
TITLES = {"reviewer": "Review", "verifier": "Second check", "security": "Security"}
REQUIRED = {"reviewer": ("change_known", "read_whole", "kinds_named", "no_hidden_orders", "tests_ran", "model_answer"),
            "verifier": ("independent", "same_change", "checks_ran", "tests_not_fewer", "review_fits", "model_answer"),
            "security": ("security_checks", "no_secret", "no_dangerous_line", "model_answer")}
SECURITY_CHECKS = ("secrets", "weaknesses", "access", "clients")  # names of fixed checks of a release (``release_gate.CHECKS``)
MAX_PARTS, MAX_FILES, MAX_BYTES = 40, 400, 1_900_000  # more than this one after the other is for a person
LOOK_S, RETRY_S = 60.0, 3600.0
PAID_TRIES = 3  # looks that cost money and still gave no answer; then a person asks why instead of paying again
_TEST = re.compile(r"(?:^|/)(?:tests?|e2e|__tests__)/|(?:^|/)test_[^/]*$|\.spec\.[jt]sx?$")
_DANGEROUS = tuple((re.compile(p, re.IGNORECASE), what) for p, what in (
    (r"\b(?:disable|no\s+force)\s+row\s+level\s+security\b", "takes away the separation of clients"), (r"\bdrop\s+policy\b", "takes away the separation of clients"),
    (r"\bdrop\s+trigger\b", "takes away a rule of the database"), (r"\bgrant\b.{0,80}\bto\s+public\b", "gives a right to everybody"),
    (r"\bverify\s*=\s*False\b|rejectUnauthorized\s*:\s*false", "does not check who answers"), (r"\bshell\s*=\s*True\b|\bos\.system\(", "starts a command from a text"),
    (r"(?<![\w.])(?:eval|exec)\(", "runs a text as a program"), (r"\bpickle\.loads?\(", "runs what is in a file"), (r"dangerouslySetInnerHTML", "shows a text as a program"),
    (r"--no-verify\b|continue-on-error\s*:\s*true", "goes past a check"), (r"\bBN_(?:LIVE_PUBLISHING|PROVIDER_REAL_ENABLED)\b[\"']?\s*[:=]\s*[\"']?1", "switches money or publishing on")))


def _sha(v: Any) -> str:
    """The same for the files as they were given and as the database gives them back (it keeps the fields of an object in its own order)."""
    return hashlib.sha256((v if isinstance(v, str) else json.dumps(v, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def _lines(f: Mapping[str, Any], sign: str) -> list[str]:
    return [x[1:] for x in str(f["patch"]).splitlines() if x.startswith(sign) and not x.startswith(sign * 3)]


def _shown(patch: str) -> str:
    """A difference without a single line (a picture, new rights of a file) shows nothing to a reader: it counts as not shown."""
    return patch if re.search(r"^@@ ", patch, re.MULTILINE) else ""


# ---- what is looked at -----------------------------------------------------------------------------------------------------------------
def keep(conn: Connection, *, commit: str, package_sha256: str, base: str, files: list[Mapping[str, str]], checks: list[Mapping[str, Any]], kinds: Mapping[str, list[str]],
         makers: list[str]) -> str:
    """``files``: every changed file with ``path``, ``status`` and ``patch`` (the unified difference to ``base``). ``conn``: the platform's own organization.
    Nothing is left out in silence: a file whose difference cannot be shown (a picture) is known by name only, and then a person looks."""
    op = operator_tenant()
    claim(conn, op, platform=True)
    rows = [{"path": str(f["path"])[:400], "status": str(f["status"])[:1], "patch": _shown(str(f.get("patch") or ""))} for f in files]
    if len(rows) > MAX_FILES or sum(len(f["patch"]) for f in rows) > MAX_BYTES:
        rows = [{"path": f["path"], "status": f["status"], "patch": ""} for f in rows][:MAX_FILES * 10]  # too much to read: known by name only, so it is held
    v = {"t": op, "c": commit, "p": package_sha256, "b": base}
    conn.execute(text(
        "INSERT INTO ai_release_changes (change_id, tenant_id, commit_sha, package_sha256, base_commit, kinds, makers, files, checks, changes_sha256) VALUES (:i, :t, :c, :p, :b,"
        " CAST(:k AS jsonb), :m, CAST(:f AS jsonb), CAST(:ch AS jsonb), :sha) ON CONFLICT (tenant_id, commit_sha, package_sha256, base_commit) DO NOTHING"),
        {**v, "i": uuid.uuid4(), "k": AG.dump([{"kind": k, "why": list(w)} for k, w in kinds.items()]), "m": sorted({m.strip()[:200] for m in makers if m.strip()}), "f": AG.dump(rows),
         "ch": AG.dump([{"id": str(c.get("id")), "result": str(c.get("result") or "missing"), "source": str(c.get("source") or "")[:400]} for c in checks]), "sha": _sha(rows)})
    return str(conn.execute(text("SELECT change_id FROM ai_release_changes WHERE tenant_id = :t AND commit_sha = :c AND package_sha256 = :p AND base_commit = :b"), v).scalar_one())


def rows(conn: Connection, commit: str, package_sha256: str) -> list[dict[str, Any]]:
    """Every answer about exactly this release, with the field names of ``core.release_reviews.Review``. That an agent could not look is no answer."""
    return [{"role": r["role"], "agent": r["identity"], "verdict": r["verdict"], "commit": r["commit_sha"], "package_sha256": r["package_sha256"], "evidence": tuple(r["evidence"]),
             "findings": r["findings"], "uncertainty": r["uncertainty"], "at": r["created_at"], "expires_at": r["valid_until"], "simulated": r["synthetic"]}
            for r in conn.execute(text("SELECT * FROM ai_release_reviews WHERE tenant_id = :t AND commit_sha = :c AND package_sha256 = :p AND answered ORDER BY seq"),
                                  {"t": operator_tenant(), "c": commit, "p": package_sha256}).mappings()]


# ---- fixed rules ---------------------------------------------------------------------------------------------------------------------------
def _ran(checks: list[dict[str, Any]], names: tuple[str, ...] | None) -> tuple[str, str]:
    """``names`` have to be there. Every other fixed check of the release counts too: no agent passes a release while one of them failed or did not run."""
    got = {c["id"]: c["result"] for c in checks}
    want = tuple(dict.fromkeys((*(names or ()), *got)))
    bad, gone = [k for k in want if got.get(k) not in ("success", "missing", None)], [k for k in want if got.get(k) in ("missing", None)]
    if bad:
        return "block", f"Failed: {', '.join(bad)}."
    return ("hold", f"Did not run: {', '.join(gone) or 'every check'}.") if gone or not want else ("pass", f"{len(want)} fixed checks ran and passed.")


def fixed(role: str, c: Mapping[str, Any], review: Mapping[str, Any] | None = None) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """(checks, passages a person should look at) from rules alone."""
    from brain_nexus.agents.central_brain.intelligence.release_tasks import parts
    from brain_nexus.agents.central_brain.prompt_assembly import neutralise
    from brain_nexus.core.redaction import secret_kinds

    ok, files, found = AG.check, c["files"], []
    code = [f for f in files if not _TEST.search(f["path"])]
    if role == "reviewer":
        n, blind = len(parts(files)), [f["path"] for f in files if not f["patch"].strip()]
        orders = [f["path"] for f in code if "instruction_like_text_neutralised" in neutralise("\n".join(_lines(f, "+"))).flags]
        ran = _ran(c["checks"], ("tests",))
        return [ok("change_known", "pass" if files else "hold", f"{len(files)} changed files." if files else "The release does not say what changed."),
                ok("read_whole", "hold" if blind or n > MAX_PARTS else "pass", f"Not shown word for word: {', '.join(blind[:5])}." if blind else f"Too long to read in {MAX_PARTS} parts."
                   if n > MAX_PARTS else f"Every changed line, in {n} parts."),
                ok("kinds_named", "pass" if c["kinds"] else "hold", ", ".join(k["kind"] for k in c["kinds"]) or "The kind of change is unknown."),
                ok("no_hidden_orders", "hold" if orders else "pass", f"A text that gives orders to a program: {', '.join(orders[:5])}." if orders else "No text gives orders to a checker."),
                ok("tests_ran", *ran)], found
    if role == "verifier":
        assert review is not None
        made = {m.lower() for m in c["makers"]}
        apart = ROLES[role][0] != review["role_id"] and WHO[role].lower() not in made and WHO["reviewer"].lower() not in made
        names = {f["path"] for f in files} | {str(k["id"]) for k in c["checks"]} | {c["changes_sha256"]}
        loose = [e for e in review["evidence"] if e.split(": ")[0] not in names]
        less = [f["path"] for f in files if _TEST.search(f["path"]) and (f["status"] == "D" or sum("assert" in x or "expect(" in x for x in _lines(f, "-"))
                                                                         > sum("assert" in x or "expect(" in x for x in _lines(f, "+")))]
        return [ok("independent", "pass" if apart else "hold", "Another agent than the makers and the reviewer."),
                ok("same_change", "pass" if _sha(files) == c["changes_sha256"] and review["change_id"] == c["change_id"] else "hold", f"Digest of the change: {c['changes_sha256'][:12]}"),
                ok("checks_ran", *_ran(c["checks"], None)),
                ok("tests_not_fewer", "hold" if less else "pass", f"Fewer checks than before in: {', '.join(less[:5])}." if less else "No test lost a check."),
                ok("review_fits", "hold" if loose or review["verdict"] != "pass" else "pass", "What the review names is in this release." if not loose and review["verdict"] == "pass"
                   else "The review is not a clear yes." if not loose else f"The review names something that is not in this release: {loose[0][:80]}")], found
    keys = [(f["path"], x) for f in files for x in _lines(f, "+") if secret_kinds(x)]
    bad = [(f["path"], x.strip(), what) for f in code for x in _lines(f, "+") for rx, what in _DANGEROUS if rx.search(x)]
    found += [{"excerpt": p, "rule": "secret", "what": "looks like a password or a key (the line itself is not kept)", "action": "BLOCK"} for p, _x in keys[:10]]
    found += [{"excerpt": f"{p}: {x}"[:240], "rule": "dangerous line", "what": what, "action": "PERSON"} for p, x, what in bad[:20]]
    return [ok("security_checks", *_ran(c["checks"], SECURITY_CHECKS)), ok("no_secret", "block" if keys else "pass", f"{len(keys)} lines look like a secret." if keys else "No line looks like a secret."),
            ok("no_dangerous_line", "hold" if bad else "pass", f"{len(bad)} lines need a person's look." if bad else "No line of a kind that needs a person's look.")], found


def judge(role: str, checks: list[dict[str, str]]) -> str:
    states, got = [c["state"] for c in checks], {c["id"]: c["state"] for c in checks}
    if "block" in states:
        return "block"
    return "pass" if all(got.get(k) == "pass" for k in REQUIRED[role]) and len(got) == len(checks) and set(states) == {"pass"} else "hold"


# ---- the agents ----------------------------------------------------------------------------------------------------------------------------
def program() -> Principal:
    return Principal(actor_id="agent:release-review", roles=frozenset({"platform_program"}), scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=False)


class ReleaseReviews:
    def __init__(self, db: Any, settings: Any, *, ai_factory: Callable[..., Any] | None = None, gateway: Callable[[], Any] | None = None):
        self.db, self.settings, self.ai_factory, self._gateway = db, settings, ai_factory, gateway

    def _model(self, role: str, run_id: str, principal: Any, purse: Purse) -> Any:
        from brain_nexus.agents.central_brain.intelligence import release_tasks as rt
        from brain_nexus.agents.central_brain.production_b9c_ai import StageAI
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway
        from brain_nexus.core import generation_activation as ga

        gw = self._gateway() if self._gateway else configure_gateway(ProviderGateway(self.db, self.settings))
        real = ga.server(self.settings) is not None or gw.real_execution_enabled()  # a server never uses the stand-in: there it is real or no answer
        task = {"reviewer": rt.REVIEWER, "verifier": rt.VERIFIER, "security": rt.SECURITY}[role]
        scope, most = Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), MOST // len(ROLES)
        if real:  # the platform pays, in the name of the person who allowed it
            gw, principal, most = purse.open(gw)
            scope = principal.scope
        ai = (self.ai_factory or StageAI)(gw, principal, scope, run_id=run_id, mode="real" if real else "mock", max_microcredits=most,
                                          tasks=frozenset({task}), attribution={"role_id": ROLES[role][0], "capability_id": ROLES[role][1], "workflow_id": "W34"})
        if real and ai.effective_mode != "real":
            raise ClientError(503, "MODEL_NOT_OPEN", ", ".join(sorted({r["code"] for r in ai.refusals}))[:200])
        return task, ai

    def _ask(self, role: str, run_id: str, c: Mapping[str, Any], review: Mapping[str, Any] | None, principal: Any, purse: Purse) -> dict[str, Any]:
        """Every part of the change, one after the other. The first part without an answer ends it: half a look is no look."""
        from brain_nexus.agents.central_brain.intelligence import release_tasks as rt
        from brain_nexus.agents.central_brain.intelligence import review_tasks as base

        out: dict[str, Any] = {"answers": [], "found": [], "cited": set(), "refs": [], "provider": "none", "model": "none", "synthetic": True, "no": "", "trail": []}
        paths = {f"file.{n}": f["path"] for n, f in enumerate(c["files"], 1)}
        checks = [f"{k['id']}: {k['result']} ({k['source']})"[:160] for k in c["checks"]][:14]
        paid = purse.orders()
        try:
            task, ai = self._model(role, run_id, principal, purse)
            for p in rt.parts(c["files"]):
                got, prov = ai.run(task, {"files": p, "checks": checks, "kinds": [f"{k['kind']}: {', '.join(k['why'])}"[:120] for k in c["kinds"]][:8],
                                          **({"trail": [x[:300] for x in review["trail"][:5]]} if review else {})})
                if prov["kind"] == "deterministic" or prov["fallback_used"] or prov["guard_findings"]:
                    raise ClientError(503, "NO_USABLE_ANSWER", "no usable answer")
                out["answers"] += got["answers"]
                out["found"] += got["findings"]
                out["trail"] += base.trail(got)
                out["cited"] |= {paths[e] for a in got["answers"] for e in a["evidence_ids"] if e in paths}
                out["cited"] |= {c["checks"][int(e.split(".")[1]) - 1]["id"] for a in got["answers"] for e in a["evidence_ids"] if re.fullmatch(r"check\.\d+", e)
                                 and int(e.split(".")[1]) <= len(c["checks"])}
                out["refs"] += [r["provider_request_ref"] for r in prov["requests"] if r.get("provider_request_ref") and not r.get("synthetic")]
                out["provider"], out["model"], out["synthetic"] = prov["provider_id"], prov["model_id"], prov["kind"] != "real"
        except Exception as e:  # noqa: BLE001 - whatever went wrong: there is no answer
            LOG.warning("a release was not looked at", extra={"event": "release_review_not_answered", "role": role, "error": type(e).__name__})
            out |= {"no": e.message if isinstance(e, ClientError) else type(e).__name__, "provider": "none", "model": "none"}
            if not out["refs"] and purse.orders() > paid:  # it was sent and may cost money, also when the answer was of no use or never came: ``due`` counts it
                out["refs"] = [f"run:{purse.run}"]
        return out

    def _change(self, conn: Connection, change_id: Any) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM ai_release_changes WHERE tenant_id = :t AND change_id = CAST(:c AS uuid)"), {"t": operator_tenant(), "c": str(change_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this release is not known here")
        return dict(r)

    def _said(self, conn: Connection, c: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """The newest answer of each agent, else the newest try."""
        return {r["role"]: dict(r) for r in conn.execute(text(
            "SELECT DISTINCT ON (role) * FROM ai_release_reviews WHERE tenant_id = :t AND commit_sha = :c AND package_sha256 = :p ORDER BY role, answered DESC, seq DESC"),
            {"t": operator_tenant(), "c": c["commit_sha"], "p": c["package_sha256"]}).mappings()}

    def look(self, change_id: Any, principal: Any = None) -> dict[str, str]:
        """Ask every agent that has not answered yet. Returns the verdict of each."""
        with self.db.scoped(operator_tenant()) as conn:
            c = self._change(conn, change_id)
            said = self._said(conn, c)
        purse = Purse(self.db, self.settings, f"{c['commit_sha']} {c['package_sha256']}")
        try:
            self._all(c, said, principal or program(), purse)
        finally:
            purse.close()
        return {k: v["verdict"] if v["answered"] else "no answer" for k, v in said.items()}

    def _all(self, c: dict[str, Any], said: dict[str, dict[str, Any]], principal: Any, purse: Purse) -> None:
        for role in ROLES:
            old = said.get(role)
            if old and old["answered"] and (old["verdict"] != "pass" or old["valid_until"] > datetime.now(timezone.utc)):
                continue
            if role == "verifier" and not (said.get("reviewer") or {}).get("answered"):
                continue  # there is nothing to check yet
            said[role] = self._one(role, c, said.get("reviewer") if role == "verifier" else None, principal, purse)

    def _one(self, role: str, c: dict[str, Any], review: dict[str, Any] | None, principal: Any, purse: Purse) -> dict[str, Any]:
        run_id = f"release-{role}-{uuid.uuid4()}"
        checks, found = fixed(role, c, review)
        stop = any(k["state"] != "pass" for k in checks)  # a person or a new release is needed already; no request is spent
        a = {"answers": [], "found": [], "cited": set(), "refs": [], "provider": "none", "model": "none", "synthetic": False, "no": "", "trail": []} if stop \
            else self._ask(role, run_id, c, review, principal, purse)
        if stop:
            checks.append(AG.check("model_answer", "hold", "Not asked: a fixed rule already decided."))
        elif a["no"]:
            checks.append(AG.check("model_answer", "hold", f"The agent could not look: {a['no']}"))
        else:
            fine = all(x["reply"] == "yes" for x in a["answers"]) and not any(f["weight"] != "note" for f in a["found"])
            checks.append(AG.check("model_answer", "pass" if fine else "hold", "Every question was answered with yes, with the files it was read from." if fine
                                   else "The agent sees something a person should look at."))
            found += [{"excerpt": f["excerpt"], "rule": f["concern"], "what": f["why"], "action": "PERSON" if f["weight"] != "note" else "NOTE"} for f in a["found"]]
        verdict = judge(role, checks)
        src = {k["id"]: k["source"] for k in c["checks"]}
        cited = sorted(a["cited"]) + [k for k in (SECURITY_CHECKS if role == "security" else ("tests",) if role == "reviewer" else tuple(src)) if k in src and k not in a["cited"]]
        evidence = [f"{e}: {src[e]}"[:500] if e in src else e for e in cited] + [c["changes_sha256"]]
        open_ = [k["text"] for k in checks if k["state"] != "pass"]
        doubts = [f"{x['question']}: {x['why']}" for x in a["answers"] if x["reply"] != "yes"]
        said = " ".join(open_ + doubts[:6]) if verdict != "pass" else " ".join(dict.fromkeys(x["why"] for x in a["answers"]))
        limits = "It read the changed lines and the results of the fixed checks. It did not start the program" + (
            ", and it did not ask a model because a fixed rule had decided." if stop else ". A stand-in model answered: this is no real look." if a["synthetic"] and not a["no"] else ".")
        row = {"i": uuid.uuid4(), "t": operator_tenant(), "ci": c["change_id"], "c": c["commit_sha"], "p": c["package_sha256"], "ro": role, "w": WHO[role], "rid": ROLES[role][0], "run": run_id,
               "an": not a["no"], "v": verdict, "ch": AG.dump(checks), "e": AG.dump(evidence[:200]), "f": (said or "Nothing to report.")[:4000], "u": limits, "pa": AG.dump(found[:40]),
               "tr": AG.dump(a["trail"][:16]), "pr": a["provider"], "m": a["model"], "rf": AG.dump(a["refs"][:100]), "s": bool(a["synthetic"] and not a["no"] and not stop),
               "un": datetime.now(timezone.utc) + timedelta(days=AG.VERDICT_DAYS)}
        try:
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                return dict(conn.execute(text(
                    "INSERT INTO ai_release_reviews (review_id, tenant_id, change_id, commit_sha, package_sha256, role, identity, role_id, run_id, answered, verdict, checks, evidence, findings,"
                    " uncertainty, passages, trail, provider_id, model_id, request_refs, synthetic, valid_until) VALUES (:i, :t, :ci, :c, :p, :ro, :w, :rid, :run, :an, :v, CAST(:ch AS jsonb),"
                    " CAST(:e AS jsonb), :f, :u, CAST(:pa AS jsonb), CAST(:tr AS jsonb), :pr, :m, CAST(:rf AS jsonb), :s, :un) RETURNING *"), row).mappings().one())
        except DBAPIError as e:
            if "AI_RELEASE_ANSWERED" not in str(getattr(e, "orig", e)):
                raise
            with self.db.scoped(operator_tenant()) as conn:  # another process was first
                return self._said(conn, c)[role]

    # ---- the program ---------------------------------------------------------------------------------------------------------------------
    def due(self) -> list[str]:
        """The newest change of each release from the last 30 days that an agent has not answered yet."""
        with self.db.scoped(operator_tenant()) as conn:
            return [str(x) for x in conn.execute(text(
                "SELECT c.change_id FROM ai_release_changes c WHERE c.tenant_id = :t AND c.commit_sha <> c.base_commit AND c.created_at > clock_timestamp() - interval '30 days'"
                " AND (SELECT count(DISTINCT v.role) FROM ai_release_reviews v WHERE v.tenant_id = c.tenant_id AND v.commit_sha = c.commit_sha AND v.package_sha256 = c.package_sha256"
                " AND v.answered) < 3 AND NOT EXISTS (SELECT 1 FROM ai_release_reviews v WHERE v.change_id = c.change_id AND NOT v.answered AND v.created_at > clock_timestamp()"
                " - interval '1 hour') AND (SELECT count(*) FROM ai_release_reviews v WHERE v.change_id = c.change_id AND NOT v.answered AND v.request_refs <> '[]'::jsonb) < :n"
                " ORDER BY c.seq DESC LIMIT 3"), {"t": operator_tenant(), "n": PAID_TRIES}).scalars()]

    # ---- people ----------------------------------------------------------------------------------------------------------------------------
    def view(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            out = []
            for c in conn.execute(text("SELECT * FROM ai_release_changes WHERE tenant_id = :t AND commit_sha <> base_commit ORDER BY seq DESC LIMIT 10"), {"t": operator_tenant()}).mappings():
                said = self._said(conn, c)
                out.append({"change_id": str(c["change_id"]), "commit": c["commit_sha"], "at": c["created_at"], "files": len(c["files"]), "kinds": [k["kind"] for k in c["kinds"]],
                            "reviews": [{"role": k, "title": TITLES[k], "role_id": ROLES[k][0], "result": "missing" if (r := said.get(k)) is None else r["verdict"] if r["answered"] else "no_answer",
                                         "simulated": bool(r and r["synthetic"]), "at": r and r["created_at"], "until": r and r["valid_until"], "evidence": r["evidence"] if r else [],
                                         "findings": r["findings"] if r else "This agent has not looked at it yet.", "uncertainty": r["uncertainty"] if r else "", "checks": r["checks"] if r else [],
                                         "found": r["passages"] if r else []} for k in ROLES]})
        return {"items": out}

    def ask_now(self, p: Principal, change_id: str) -> dict[str, Any]:
        """A Super Admin asks the agents on a computer where the models may answer; on a server the worker with the keys does it by itself."""
        from brain_nexus.core import generation_activation as ga

        require_platform_admin(p)
        if ga.server(self.settings) is not None:
            raise ClientError(409, "RELEASE_REVIEW_BY_WORKER", "the agents look at each release by themselves within an hour")
        said = self.look(change_id, p)
        with self.db.scoped(operator_tenant()) as conn:
            ClientStore(self.db, self.settings)._audit(conn, operator_tenant(), p.actor_id, "release.agents_asked", change_id, said)
        return self.view(p)


def start_loop(db: Any, settings: Any, stop: threading.Event, look_s: float = LOOK_S) -> threading.Thread | None:
    """In the worker that holds the keys of the models, on a server only."""
    from brain_nexus.core.generation_activation import server

    if db is None or server(settings) is None:
        return None
    me = ReleaseReviews(db, settings)

    def run() -> None:
        while not stop.is_set():
            try:
                for c in me.due():
                    me.look(c)
            except Exception as e:  # noqa: BLE001 - the worker goes on; without a review a release waits
                LOG.warning("releases were not looked at", extra={"event": "release_reviews_failed", "error": type(e).__name__})
            stop.wait(look_s)
    t = threading.Thread(target=run, name="release-reviews", daemon=True)
    t.start()
    return t


__all__ = ["REQUIRED", "ROLES", "ReleaseReviews", "TITLES", "WHO", "fixed", "judge", "keep", "rows", "start_loop"]
