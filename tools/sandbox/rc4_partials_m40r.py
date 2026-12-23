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

Outputs: docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv (one row per partial requirement and per blocking triple) and a
summary on stdout. No reference text is reproduced (IDs, counts and the classifier's own paraphrased topics only).

    python -I tools/sandbox/rc4_partials_m40r.py
"""

from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

STATUS_CSV = ROOT / "docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv"
TRACE_CSV = ROOT / "docs/sandbox/TRACEABILITY_MATRIX.csv"
OUT_CSV = ROOT / "docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv"


def main() -> int:
    import os

    os.environ.setdefault("BN_ENV", "test")  # registry import only; nothing is executed
    from brain_nexus.agents.central_brain.registry import CentralRegistry
    from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
    from brain_nexus.prompt_registry.snapshot import pinned_snapshot

    reg = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)
    status = list(csv.DictReader(STATUS_CSV.open(encoding="utf-8")))
    trace = [r for r in csv.DictReader(TRACE_CSV.open(encoding="utf-8")) if r["row_type"] == "triple"]

    partial_caps = {r["item_id"] for r in status if r["item_type"] == "registry.capability" and r["status"] == "partial"}
    blocking: dict[str, list[dict]] = defaultdict(list)
    for t in trace:
        if t["capability_id"] in partial_caps and t["execution_status"] != "EXECUTABLE":
            wf = reg.workflows.get(t["workflow_id"])
            steps = [st.index for st in (wf.steps if wf else ()) if st.owner_id == t["role_id"]]
            declared = reg.declared_workflows(t["role_id"], t["capability_id"])
            blocking[t["capability_id"]].append({
                "role": t["role_id"], "workflow": t["workflow_id"], "exec": t["execution_status"],
                "owned_steps": steps, "declared": list(declared),
                "verdict": "placed" if steps else "unplaced"})

    rows: list[dict] = []
    for cap in sorted(blocking):
        for b in blocking[cap]:
            rows.append({
                "row": "triple", "item_id": f"{b['role']}/{cap}/{b['workflow']}", "item_type": "triple",
                "topic": next((r["topic"] for r in status if r["item_id"] == cap and r["item_type"] == "registry.capability"), ""),
                "linked_partial_capabilities": cap, "verdict": b["verdict"],
                "evidence": (f"workflow {b['workflow']} steps owned by {b['role']}: {b['owned_steps'] or 'none'}; "
                             f"handler declared for {b['declared'] or 'none'}; matrix {b['exec']}"),
                "missing": ("runtime declaration for this workflow (handler exists)" if b["verdict"] == "placed"
                            else "no RC4 step reaches this role in this workflow"),
                "dependency_or_authorization": ("none beyond tests + named reviewer (DoD)" if b["verdict"] == "placed"
                                                else "owner/L00 routing or out-of-scope decision (not fabricated)"),
                "proposed_fix": ("declare the handler for the workflow after checking the step contract; add a "
                                 "plan-step test" if b["verdict"] == "placed"
                                 else "prepare a decision record for L00; no code change until decided"),
            })

    req = [r for r in status if r["item_type"].startswith("requirement.") and r["status"] == "partial"]
    for r in sorted(req, key=lambda x: x["item_id"]):
        caps = sorted({tok.split(":")[0] for tok in r["remaining_technical_work"].replace(",", " ").split()
                       if ":" in tok and tok.split(":")[0] in partial_caps})
        verdicts = Counter(b["verdict"] for c in caps for b in blocking.get(c, []))
        rows.append({
            "row": "requirement", "item_id": r["item_id"], "item_type": r["item_type"], "topic": r["topic"],
            "linked_partial_capabilities": " ".join(caps) or "-",
            "verdict": ("placed-only" if verdicts and not verdicts["unplaced"] else
                        "unplaced-only" if verdicts and not verdicts["placed"] else
                        "mixed" if verdicts else "no-capability-link"),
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
    print(f"partial requirements: {len(reqs)} ({dict(Counter(x['verdict'] for x in reqs))})")
    print(f"written: {OUT_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
