#!/usr/bin/env python3
"""Mission 40 recovery, Section 6: per-item audit of the RC4 'partial' rows (sandbox, pre-T00; AI-run, not gate evidence).

Deterministic, read-only. Inputs: docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv (classifier output),
docs/sandbox/TRACEABILITY_MATRIX.csv (triples) and the backend's pinned registry + implementation table (imported from
apps/backend/src). For every (role, capability, workflow) triple that keeps a capability 'partial' it answers the
question the classifier cannot: does the RC4 workflow have a step OWNED by that role?

* ``placed`` (the workflow has a step owned by the role): the RC4 registry places the capability there and only the
  runtime declaration is missing. That is a dependency-independent engineering gap, PROVIDED the handler is valid
  for that step's inputs/outputs (each one must be checked and tested before it is declared).
* ``unplaced`` (no step of the workflow is owned by the role): the capability registry claims a workflow whose steps
  never reach the role. Code cannot honestly close this; it needs an owner/L00 routing or out-of-scope decision.
* ``placed-post-publication``: the owned step is the publication step itself (A29) or comes after it. With live
  publishing OFF its inputs (a real placement, receipts, performance after release) never exist in the sandbox, so a
  handler there would be meaningless: gated by T47 -> T50 -> T51, not engineering.

Mission 41 S7: docs/sandbox/RC4_PLACEMENT_DECISIONS.json lists the triples an engineering lane could not place
truthfully (each with its reason, the lane that found it and ``decision_needed: owner/L00``). A listed triple that
still blocks a partial capability is classified ``unplaced`` with that exact reason, whatever the step ownership
says. The file carries no verdict of its own and can only make a triple ``unplaced``: it never improves a row's
status (a listed triple that no longer blocks is reported as a stale record and changes nothing).

Outputs: docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv (one row per partial requirement and per blocking triple) and a
summary on stdout. No reference text is reproduced (IDs, counts and the classifier's own paraphrased topics only).

    python -I tools/sandbox/rc4_partials_m40r.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

STATUS_CSV = ROOT / "docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv"
TRACE_CSV = ROOT / "docs/sandbox/TRACEABILITY_MATRIX.csv"
OUT_CSV = ROOT / "docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv"
DECISIONS_JSON = ROOT / "docs/sandbox/RC4_PLACEMENT_DECISIONS.json"  # Mission 41 S7
TRIPLE_ID = re.compile(r"^A\d{2}/C\d{3}/W\d{2}$")


def load_decisions(path: Path = DECISIONS_JSON) -> dict[str, dict]:
    """Mission 41 S7: the owner/L00 decision records, keyed by ``role/capability/workflow``. Fails closed on a
    malformed record; a record never carries a verdict (the only effect it can have is 'unplaced')."""
    if not path.exists():
        return {}
    out: dict[str, dict] = {}
    for d in json.loads(path.read_text(encoding="utf-8")).get("decisions", []):
        t = str(d.get("triple", ""))
        if not TRIPLE_ID.match(t) or t in out:
            raise SystemExit(f"{path.name}: invalid or duplicate triple {t!r}")
        if d.get("decision_needed") != "owner/L00" or not str(d.get("reason", "")).strip() or not d.get("lane"):
            raise SystemExit(f"{path.name}: {t} needs a reason, a lane and decision_needed 'owner/L00'")
        if "verdict" in d:
            raise SystemExit(f"{path.name}: {t} must not carry a verdict (a record can only make a triple 'unplaced')")
        out[t] = d
    return out


def main() -> int:
    import os

    os.environ.setdefault("BN_ENV", "test")  # registry import only; nothing is executed
    from brain_nexus.agents.central_brain.registry import CentralRegistry
    from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
    from brain_nexus.prompt_registry.snapshot import pinned_snapshot

    from brain_nexus.agents.central_brain.planner import PUBLISH_ROLES

    reg = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)
    first_pub = {wid: min((st.index for st in w.steps if st.owner_id in PUBLISH_ROLES), default=None)
                 for wid, w in reg.workflows.items()}
    status = list(csv.DictReader(STATUS_CSV.open(encoding="utf-8")))
    trace = [r for r in csv.DictReader(TRACE_CSV.open(encoding="utf-8")) if r["row_type"] == "triple"]

    partial_caps = {r["item_id"] for r in status if r["item_type"] == "registry.capability" and r["status"] == "partial"}
    decisions = load_decisions()  # Mission 41 S7
    blocking: dict[str, list[dict]] = defaultdict(list)
    for t in trace:
        if t["capability_id"] in partial_caps and t["execution_status"] != "EXECUTABLE":
            wf = reg.workflows.get(t["workflow_id"])
            steps = [st.index for st in (wf.steps if wf else ()) if st.owner_id == t["role_id"]]
            declared = reg.declared_workflows(t["role_id"], t["capability_id"])
            fp = first_pub.get(t["workflow_id"])
            pre = [i for i in steps if fp is None or i < fp]
            verdict = ("unplaced" if not steps else "placed" if pre else "placed-post-publication")
            dec = decisions.get(f"{t['role_id']}/{t['capability_id']}/{t['workflow_id']}")  # Mission 41 S7
            blocking[t["capability_id"]].append({
                "role": t["role_id"], "workflow": t["workflow_id"], "exec": t["execution_status"],
                "owned_steps": steps, "pre_publication_steps": pre, "declared": list(declared),
                "first_publication_step": fp, "computed": verdict, "decision": dec,
                "verdict": "unplaced" if dec is not None else verdict})

    rows: list[dict] = []
    for cap in sorted(blocking):
        for b in blocking[cap]:
            dec = b["decision"]  # Mission 41 S7: a recorded owner/L00 decision need (verdict 'unplaced')
            rows.append({
                "row": "triple", "item_id": f"{b['role']}/{cap}/{b['workflow']}", "item_type": "triple",
                "topic": next((r["topic"] for r in status if r["item_id"] == cap and r["item_type"] == "registry.capability"), ""),
                "linked_partial_capabilities": cap, "verdict": b["verdict"],
                "evidence": (f"workflow {b['workflow']} steps owned by {b['role']}: {b['owned_steps'] or 'none'} "
                             f"(first publication step: {b['first_publication_step'] or 'none'}); "
                             f"handler declared for {b['declared'] or 'none'}; matrix {b['exec']}"
                             + (f"; decision record ({dec['lane']}, {DECISIONS_JSON.name}): step ownership alone would "
                                f"say {b['computed']}" if dec else "")),
                "missing": dec["reason"] if dec else {
                    "placed": "runtime declaration/route for a pre-publication step (handler exists)",
                    "placed-post-publication": "inputs that exist only after a real publication",
                    "unplaced": "no RC4 step reaches this role in this workflow"}[b["verdict"]],
                "dependency_or_authorization": (str(dec.get("unblocked_by") or "owner/L00 decision (not fabricated)")
                                                if dec else {
                    "placed": "none beyond tests + named reviewer (DoD)",
                    "placed-post-publication": "T47 independent gate -> T50 named human GO -> T51 single canary",
                    "unplaced": "owner/L00 routing or out-of-scope decision (not fabricated)"}[b["verdict"]]),
                "proposed_fix": (f"none until the owner/L00 decision is recorded ({DECISIONS_JSON.name})" if dec else {
                    "placed": "check the step contract; add a format variant + input builder; plan-step test",
                    "placed-post-publication": "none in the sandbox (a handler without real inputs would be meaningless)",
                    "unplaced": "prepare a decision record for L00; no code change until decided"}[b["verdict"]]),
            })

    req = [r for r in status if r["item_type"].startswith("requirement.") and r["status"] == "partial"]
    for r in sorted(req, key=lambda x: x["item_id"]):
        caps = sorted({tok.split(":")[0] for tok in r["remaining_technical_work"].replace(",", " ").split()
                       if ":" in tok and tok.split(":")[0] in partial_caps})
        verdicts = Counter(b["verdict"] for c in caps for b in blocking.get(c, []))
        kinds = sorted(verdicts)
        rows.append({
            "row": "requirement", "item_id": r["item_id"], "item_type": r["item_type"], "topic": r["topic"],
            "linked_partial_capabilities": " ".join(caps) or "-",
            "verdict": ("no-capability-link" if not kinds else kinds[0] + "-only" if len(kinds) == 1
                        else "mixed:" + "+".join(kinds)),
            "evidence": f"classifier: {r['remaining_technical_work'][:240]}",
            "missing": "see the linked capabilities' triple rows",
            "dependency_or_authorization": r["required_authorization"][:200],
            "proposed_fix": "close the linked triples (placed: engineering; unplaced: L00 decision)",
        })

    with OUT_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    tri = [x for x in rows if x["row"] == "triple"]
    reqs = [x for x in rows if x["row"] == "requirement"]
    print(f"partial capabilities: {len(partial_caps)}; blocking triples: {len(tri)} "
          f"({dict(Counter(x['verdict'] for x in tri))})")
    applied = [b for c in blocking.values() for b in c if b["decision"] is not None]  # Mission 41 S7
    seen = {f"{b['role']}/{cap}/{b['workflow']}" for cap, bs in blocking.items() for b in bs}
    print(f"decision records ({DECISIONS_JSON.name}): {len(decisions)} listed, {len(applied)} applied as unplaced "
          f"(step ownership alone: {dict(Counter(b['computed'] for b in applied))}); stale (no longer blocking a "
          f"partial capability, nothing changed): {sorted(set(decisions) - seen) or 'none'}")
    print(f"partial requirements: {len(reqs)} ({dict(Counter(x['verdict'] for x in reqs))})")
    print(f"written: {OUT_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
