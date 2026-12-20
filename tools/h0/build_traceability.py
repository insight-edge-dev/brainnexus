#!/usr/bin/env python3
"""Final mission fm-1: build the definitive sandbox traceability matrix (pre-T00).

Run from the repository root with the backend venv (it imports the live registry; no database, no network):

    apps/backend/.venv/Scripts/python.exe tools/h0/build_traceability.py        # Windows
    apps/backend/.venv/bin/python tools/h0/build_traceability.py                # POSIX

Inputs (read-only): ``docs/h0/REQUIREMENTS_TRACEABILITY.json`` (627 requirement IDs, copied verbatim from the
official registries), ``docs/h0/TICKET_MAPPING.csv`` (185 BUILD tickets), ``docs/h0/TASK_ALLOCATION.csv`` (52 tasks)
and the live Central Brain registry (pinned RC3 snapshot: 65 roles, 185 capabilities, 34 workflows, 504 mappings),
with ``agents/central_brain/runtime_paths.py`` for runtime entry points. Requirement IDs come only from docs/h0.

Outputs: ``docs/sandbox/TRACEABILITY_MATRIX.csv`` (one row per role-capability-workflow triple, role, capability,
workflow, task and remaining inherited requirement) and ``docs/sandbox/TRACEABILITY_MATRIX.md`` (counts summary).
Each row carries exactly one classification:

  Implemented and tested · Implemented but not live-validated · Technically incomplete ·
  Blocked by external authorization · Disabled by scope · Pending formal acceptance

"Implemented and tested" is an engineering status of the sandbox (AI-run tests), never VERIFIED: every item still
needs a named independent reviewer, and nothing here is production evidence.
"""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))
os.environ.setdefault("BN_CONFIG_FILES", "0")

from brain_nexus.agents.central_brain import planner as P  # noqa: E402
from brain_nexus.agents.central_brain.runtime_paths import entry_points, primary  # noqa: E402
from brain_nexus.agents.central_brain.service import default_registry  # noqa: E402

IT = "Implemented and tested"
NLV = "Implemented but not live-validated"
TI = "Technically incomplete"
BEA = "Blocked by external authorization"
DS = "Disabled by scope"
PFA = "Pending formal acceptance"
CLASSES = (IT, NLV, TI, BEA, DS, PFA)

DISABLED_PLATFORMS = {"Instagram", "Facebook", "X", "Telegram"}
WEBSITE = "Own Website / First-party"
GOOGLE = "Google / Search"
OPENAI_CHAIN = ("model assistance: OpenAI authorization chain (owner verify, authorize, independent billing "
                "approval, written GO; real spend cap 0) - deterministic fallback runs today")
REVIEW_GATE = "named independent reviewer (DoD)"
# Lane fm-4-media connects these handlers; until integrated they are counted but have no runtime path.
PENDING_MEDIA = {("A19", "C028"), ("A20", "C025"), ("A21", "C029"), ("A21", "C032"), ("A22", "C063"), ("A43", "C030")}

# Exact dependency of every capability that is NOT implemented (or not declared for a mapped workflow). Sources:
# docs/sandbox/REMAINING_REQUIREMENTS.csv (Batch 9) updated by fm-1; RC4 record cited in each text.
DEPENDENCY: dict[str, tuple[str, str]] = {
    "C012": (BEA, "W12 step 6 (A32) is NOT_REACHED: step 5 publication confirmation needs live publishing (T50/T51); "
                  "authorized feedback ingestion absent (analytics.native_b8e.FeedbackSource ships disabled)"),
    "C054": (BEA, "W12 step 6 not reached (publication, T50/T51); YouTube community-post eligibility of the account "
                  "unknown (QA501-Q04-01 account inventory); authorized feedback ingestion absent"),
    "C098": (BEA, "W12 step 6 not reached (publication, T50/T51); WhatsApp channel poll feature eligibility unknown; "
                  "authorized feedback ingestion absent"),
    "C053": (BEA, "YouTube live-streaming entitlement and a stream-key vault reference absent; live publishing OFF"),
    "C097": (BEA, "authorized news/trend connector (RC4 A06 inputs 'Permitted news sources'); W03 runs on the "
                  "research platform, a WhatsApp breaking update needs a verified-event source and approval route"),
    "C099": (BEA, "publication records of approved updates (live publishing OFF) and an owner decision on a WhatsApp "
                  "route at W11/W12 (A17 owns W11 step 1 on the article platform; no WhatsApp W12 step for A17)"),
    "C100": (BEA, "no consistent placement: C100 maps to W12/W16 but A30 supports W14/W18 (RC4); owner/L00 routing "
                  "decision + permitted directory/search observation source"),
    "C102": (BEA, "live publishing OFF; T47 independent gate, T50 named human GO, T51 canary pending; WhatsApp "
                  "channel adapter account/permissions (QA501-Q04-01)"),
    "C120": (BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision; B-12)"),
    "C123": (BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision; B-12)"),
    "C124": (BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision; B-12)"),
    "C128": (BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision; B-12)"),
    "C129": (BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision; B-12)"),
}
# Workflows whose steps all run but whose run ends HELD for an external reason (docs/sandbox B6-B9 lane docs).
WORKFLOW_HOLDS: dict[str, str] = {
    "W13": "step 5 needs an independent human; website deploy HOLD; google_seo isolation evidence awaits approval",
    "W15": "no ACTIVE destination, consent or link-rule entries; no GO post approval for C101; step 6 prepare-only",
    "W25": "step 6 is a go/no-go request only (T50 GO absent); step 7 T51 canary BLOCKED",
    "W31": "plans, caps, payment gateway and invoice policy PENDING_OWNER (sandbox calculation only)",
    "W34": "T19/T47/T50/T51/T48 PENDING: checklists only, never acceptance evidence",
}
# A mapped triple whose pair is implemented for other workflows only (no RC4 placement for this workflow).
UNDECLARED_REASON = ("no RC4 placement for this workflow: the role owns no step here and the workflow is not in "
                     "agents[].supportingWorkflows (or the step is pinned to another capability's spec output); "
                     "owner/L00 routing decision")


def load_h0() -> tuple[list[dict], dict[str, dict], list[dict]]:
    tr = json.loads((ROOT / "docs/h0/REQUIREMENTS_TRACEABILITY.json").read_text(encoding="utf-8"))["requirements"]
    with (ROOT / "docs/h0/TICKET_MAPPING.csv").open(encoding="utf-8") as f:
        tickets = {r["capability_id"]: r for r in csv.DictReader(f)}
    with (ROOT / "docs/h0/TASK_ALLOCATION.csv").open(encoding="utf-8") as f:
        tasks = list(csv.DictReader(f))
    return tr, tickets, tasks


def classify_triple(reg, eps, r: str, c: str, w: str) -> tuple[str, str, str, str, str, str, str]:
    """(classification, execution_status, implementation, runtime, tests, dependency, gate)."""
    cap = reg.capabilities[c]
    impl_any = reg.implementation(r, c)
    impl = reg.implementation(r, c, w)
    gate = REVIEW_GATE
    if r == "A29":
        gate = "T47 independent gate -> T50 named human GO -> T51 canary (publishing); " + REVIEW_GATE
    if impl is None:
        if cap.platform in DISABLED_PLATFORMS:
            return (DS, "NOT_IMPLEMENTED", "-", "-", "-",
                    f"client scope: {cap.platform} OFF/EXCLUDED (CLIENT_SCOPE_MAPPING.json); publish gate denies "
                    f"PLATFORM_DISABLED", "approved isolation evidence (L00 + independent reviewer)")
        if impl_any is not None:
            return (BEA, "IMPLEMENTED_OTHER_WORKFLOWS", f"{impl_any.handler.__module__}", "-",
                    f"{len(impl_any.tests)} tests (other workflows)", UNDECLARED_REASON, "owner/L00 routing decision")
        cls, dep = DEPENDENCY.get(c, (TI, "no sandbox implementation and no recorded external dependency"))
        if cap.platform == WEBSITE:
            gate = "CONFIRM_WEBSITE_OFF owner decision; website deployment HOLD"
        return (cls, "NOT_IMPLEMENTED", "-", "-", "-", dep, gate)
    loc = f"{impl.handler.__module__.replace('brain_nexus.', '')}:{getattr(impl.handler, '__qualname__', '?')}"
    tests = f"{len(impl.tests)}: " + "; ".join(impl.tests[:2]) + (" ..." if len(impl.tests) > 2 else "")
    ep = eps.get((r, c, w), [])
    runtime = " | ".join(f"{e.kind}: {e.detail}" for e in ep[:3]) + (f" (+{len(ep) - 3})" if len(ep) > 3 else "")
    if not ep:
        if (r, c) in PENDING_MEDIA:
            return (TI, "COUNTED_NO_RUNTIME_PATH", loc, "-", tests,
                    "runtime entry point pending lane fm-4-media integration (render/probe/licence records)", gate)
        return (TI, "COUNTED_NO_RUNTIME_PATH", loc, "-", tests, "no runtime entry point", gate)
    p = primary(ep)
    assert p is not None
    dep = "-"
    cls = IT
    if impl.uses_provider:
        cls, dep = NLV, OPENAI_CHAIN
    if p.kind == "routing_proposal":
        cls = PFA
        dep = "PROPOSED routing proposal: owner/L00 ADR acceptance (opt-in; OFF in staging/production)"
        gate = "ADR acceptance (owner/L00); " + REVIEW_GATE
    if cap.platform == GOOGLE:
        cls = PFA
        dep = "google_seo is OFF by client scope: deny-state/isolation proof exists; requires approved isolation " \
              "evidence (L00 + independent reviewer)"
        gate = "approved isolation evidence; " + REVIEW_GATE
    if r == "A29" and cls == IT:
        dep = "prepare-only (intent/lock); the publishing adapter is never called while live publishing is OFF"
    return (cls, "EXECUTABLE", loc, runtime, tests, dep, gate)


def main() -> int:
    reg = default_registry()
    eps = entry_points(reg)
    tr, tickets, tasks = load_h0()
    req_by_cap: dict[str, str] = {}
    for q in tr:
        if q["group"] == "inherited.acceptances.capability" and q.get("capability"):
            req_by_cap[q["capability"]] = q["id"]
    rows: list[dict[str, str]] = []

    def add(**kw: str) -> None:
        assert kw["classification"] in CLASSES, kw
        rows.append(kw)

    triple_cls: dict[tuple[str, str, str], tuple] = {}
    for r, c, w in sorted(reg.mappings, key=lambda t: (t[1], t[0], t[2])):
        res = classify_triple(reg, eps, r, c, w)
        triple_cls[(r, c, w)] = res
        cls, st, loc, rt, tests, dep, gate = res
        tk = tickets.get(c, {})
        add(row_type="triple", requirement_id=req_by_cap.get(c, "-"), ticket_id=tk.get("ticket_id", "-"),
            task_ids=tk.get("task_dependencies", "-"), role_id=r, capability_id=c, workflow_id=w,
            platform=reg.capabilities[c].platform, implementation_location=loc, runtime_entry_point=rt,
            test_coverage=tests, execution_status=st, external_dependency=dep, applicable_gate=gate,
            classification=cls)

    # an executable path wins; otherwise a technical gap is reported before an external block
    order = {k: i for i, k in enumerate((IT, NLV, PFA, TI, BEA, DS))}

    def best(items: list[tuple]) -> tuple:
        return min(items, key=lambda x: order[x[0]])

    for c, cap in sorted(reg.capabilities.items()):
        items = [v for (r, c2, w), v in triple_cls.items() if c2 == c]
        b = best(items) if items else (TI, "NO_MAPPING", "-", "-", "-", "no role mapping", REVIEW_GATE)
        tk = tickets.get(c, {})
        n_exec = sum(1 for v in items if v[1] == "EXECUTABLE")
        add(row_type="capability", requirement_id=req_by_cap.get(c, "-"), ticket_id=tk.get("ticket_id", "-"),
            task_ids=tk.get("task_dependencies", "-"), role_id=cap.owner_id, capability_id=c,
            workflow_id=" ".join(sorted({w for (_, c2, w) in triple_cls if c2 == c})), platform=cap.platform,
            implementation_location=b[2], runtime_entry_point=b[3], test_coverage=b[4],
            execution_status=f"{b[1]} ({n_exec}/{len(items)} mapped workflows executable)",
            external_dependency=b[5], applicable_gate=b[6], classification=b[0])

    for a in sorted(reg.agents):
        items = [v for (r, _, _), v in triple_cls.items() if r == a]
        b = best(items) if items else (TI, "-", "-", "-", "-", "-", REVIEW_GATE)
        execs = sorted({c for (r, c, _), v in triple_cls.items() if r == a and v[1] == "EXECUTABLE"})
        add(row_type="role", requirement_id=a, ticket_id="-", task_ids="-", role_id=a, capability_id=" ".join(execs),
            workflow_id="-", platform="-", implementation_location="registry data (shared engine, ADR-0005)",
            runtime_entry_point=b[3], test_coverage=b[4],
            execution_status=f"{reg.agent_status(a).value} ({len(execs)} executable capabilities)",
            external_dependency=b[5], applicable_gate=b[6], classification=b[0])

    plats = {}
    for (_i, platform), wf in P.WORKFLOW_FOR.items():
        plats.setdefault(wf, platform)
    plats.setdefault("W10", "whatsapp")
    plats.setdefault("W08", "youtube")
    planner = P.Planner(reg)
    for wid, wf in sorted(reg.workflows.items()):
        plat = plats.get(wid)
        executable, blocked, missing, not_reached = [], [], [], []
        for st in wf.steps:
            if plat is None:
                missing.append(st.index)
                continue
            d = planner.route(wid, st.index, st.owner_id, plat, None)
            if blocked:
                not_reached.append(st.index)
            elif d.capability_id and d.authorized:
                executable.append(st.index)
            elif st.owner_id in P.PUBLISH_ROLES:
                blocked.append(st.index)
            else:
                missing.append(st.index)
        n = len(wf.steps)
        if blocked or missing:
            cls = BEA if not missing else TI
            dep = (f"steps {blocked} BLOCKED_BY_POLICY (live publishing OFF; T47/T50/T51)" if blocked else "") + \
                  (f"; steps {not_reached} NOT_REACHED after the blocked publishing step" if not_reached else "") + \
                  (f"; steps {missing} have no executable capability on {plat}" if missing else "")
        elif wid in WORKFLOW_HOLDS:
            cls, dep = BEA, WORKFLOW_HOLDS[wid]
        else:
            cls = IT
            dep = "-"
        add(row_type="workflow", requirement_id=wid, ticket_id="-", task_ids="-", role_id="-", capability_id="-",
            workflow_id=wid, platform=plat or "-", implementation_location="agents/central_brain/planner.py + service.py",
            runtime_entry_point=f"POST /sandbox/v1/brain/executions (platform {plat})" if plat else "-",
            test_coverage="-", execution_status=f"{len(executable)}/{n} steps executable in the default plan",
            external_dependency=dep.strip("; ") or "-", applicable_gate=REVIEW_GATE, classification=cls)

    gates = {"T00": "H0 private readiness intake (named leads, reviewers, accounts, servers)",
             "T19": "independent staging evidence (L06)", "T47": "independent production gate",
             "T50": "named human GO after T47", "T51": "single exact canary after T50", "T48": "post-canary expansion"}
    for t in tasks:
        tid = t["task_id"]
        if tid in gates:
            cls, dep = BEA, gates[tid]
        else:
            cls, dep = PFA, ("task DoD needs a named owner + named independent reviewer (H0 PENDING); sandbox "
                             "prototypes are not task completion (ADR-0021)")
        add(row_type="task", requirement_id=tid, ticket_id=t.get("related_tickets", "-") or "-", task_ids=tid,
            role_id=t.get("owner_role", "-"), capability_id="-", workflow_id="-", platform="-",
            implementation_location="-", runtime_entry_point="-", test_coverage="-",
            execution_status=f"official status {t.get('status', '-')}", external_dependency=dep,
            applicable_gate=gates.get(tid, REVIEW_GATE), classification=cls)

    for q in tr:
        if q["group"] in ("inherited.acceptances.capability", "inherited.roles"):
            continue  # covered by the capability and role rows above
        app = q.get("proposed_applicability", "")
        rel = q.get("related_tickets", [])
        rel_caps = [x.replace("BUILD-", "") for x in rel]
        n_exec = sum(1 for c in rel_caps if any(v[1] == "EXECUTABLE" for (r, c2, w), v in triple_cls.items()
                                                 if c2 == c))
        if "CONFIRM_WEBSITE_OFF" in app:
            cls, dep = BEA, "website scope PENDING (CONFIRM_WEBSITE_OFF owner decision)"
        elif "ISOLATION_PROOF_REQUIRED" in app:
            cls, dep = DS, "disabled/excluded route: approved isolation (deny-state) evidence required"
        else:
            cls, dep = PFA, (f"requires {'PRIVATE_ACTUAL ' if q['group'].startswith('team_query') else ''}evidence "
                             f"and a named distinct verifier ({q.get('official_evidence_state', 'PENDING')})")
        add(row_type="requirement", requirement_id=q["id"], ticket_id=f"{len(rel)} related tickets",
            task_ids=" ".join(q.get("related_tasks", [])) or "-", role_id=q.get("owner_role", "-") or "-",
            capability_id="-", workflow_id=" ".join(q.get("workflows", []) or []) or "-",
            platform=q.get("platform") or "-", implementation_location="see related ticket rows",
            runtime_entry_point="-", test_coverage="-",
            execution_status=f"{n_exec}/{len(rel_caps)} related capabilities executable in the sandbox",
            external_dependency=dep, applicable_gate=REVIEW_GATE, classification=cls)

    out = ROOT / "docs/sandbox/TRACEABILITY_MATRIX.csv"
    cols = ["row_type", "requirement_id", "ticket_id", "task_ids", "role_id", "capability_id", "workflow_id",
            "platform", "implementation_location", "runtime_entry_point", "test_coverage", "execution_status",
            "external_dependency", "applicable_gate", "classification"]
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    counts = reg.counts()
    by = Counter((r["row_type"], r["classification"]) for r in rows)
    types = ("triple", "capability", "role", "workflow", "task", "requirement")
    md = ["# Traceability matrix (sandbox, pre-T00; generated)", "",
          "Generated by `tools/h0/build_traceability.py` from the live registry and `docs/h0` (requirement IDs only "
          "from `docs/h0`). Machine view: `TRACEABILITY_MATRIX.csv` (one row per role-capability-workflow triple, "
          "capability, role, workflow, task and remaining inherited requirement). Nothing here is VERIFIED: "
          "\"Implemented and tested\" means AI-run sandbox tests pass; a named independent reviewer is still required.",
          "", f"Registry counts: roles executable **{counts['executable']}/{counts['defined']}**, capabilities "
          f"executable **{counts['executable_capabilities']}/{counts['capabilities']}**, mappings "
          f"{counts['role_mappings']}, workflows {counts['workflows']}.", "",
          "| Row type | Rows | " + " | ".join(CLASSES) + " |", "|---|---|" + "---|" * len(CLASSES)]
    for t in types:
        n = sum(1 for r in rows if r["row_type"] == t)
        md.append(f"| {t} | {n} | " + " | ".join(str(by.get((t, c), 0)) for c in CLASSES) + " |")
    unreached = sorted(f"{r} {c} {w}" for (r, c, w), e in eps.items() if not e)
    md += ["", "Runtime entry points (triples): " + ", ".join(
        f"{k} {v}" for k, v in sorted(Counter(primary(e).kind for e in eps.values() if e).items())) +
        f"; implemented but unreachable: {len(unreached)}" + (f" ({', '.join(unreached)})" if unreached else ""), "",
        "Classification rules: disabled platform (Instagram/Facebook/X/Telegram) -> Disabled by scope; website "
        "(Own Website / First-party) or a missing authorization/route decision -> Blocked by external authorization; "
        "reachable only through a PROPOSED routing proposal, or google_seo (isolation evidence approval) -> Pending "
        "formal acceptance; reachable and provider-assisted -> Implemented but not live-validated (real cap 0); "
        "reachable and deterministic -> Implemented and tested; implemented but without a runtime entry point -> "
        "Technically incomplete. Tasks: T00/T19/T47/T50/T51/T48 -> Blocked by external authorization, others -> "
        "Pending formal acceptance (named owner + reviewer). Inherited acceptances/leaves: by proposed "
        "applicability (isolation proof -> Disabled by scope; CONFIRM_WEBSITE_OFF -> Blocked by external "
        "authorization; otherwise Pending formal acceptance: they need PRIVATE_ACTUAL evidence and a named distinct "
        "verifier; the CSV shows how many related capabilities are executable). A per-acceptance reading is the "
        "L06 reviewer's.", ""]
    (ROOT / "docs/sandbox/TRACEABILITY_MATRIX.md").write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {len(rows)} rows; {counts['executable']}/65 roles, {counts['executable_capabilities']}/185 "
          f"capabilities; unreachable {len(unreached)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
