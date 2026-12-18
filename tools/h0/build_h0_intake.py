"""Build the UNSIGNED H0 intake draft from real repository facts, for the Bible's own structural checker.

    py -3.12 -I tools/h0/build_h0_intake.py <V501_LOCKED_BASELINE dir> <TEAM_REQUIREMENTS_TREE_RC3.json> <out.json> [assignments.json]

With an assignments file (template: docs/h0/intake/assignments.example.json), the result is the PRIVATE
intake. Because the repository is public (owner decision 2026-12-19), keep both the assignments file and
its output in the git-ignored ``.local/h0/``. The builder refuses to write a filled intake anywhere else.

Rules (H0_PRIVATE_REPO_DISCOVERY_V501.md: "Unknown command/dependency stays HELD; never invent"):
* Every human input (owners, reviewers, approver, capacity, ETA, review time) is ``null``. Never "PENDING":
  the reference ``ident()`` check accepts that string as an identity and would hide the gap.
* ``mode`` stays "draft". This file is an AI-prepared draft, not the private intake.
* Every task is ``HELD``: T00 is unsigned (B-21). Sandbox checks that exist today are attached under
  ``sandbox_check`` (from docs/h0/evidence/sandbox_tasks/RUNS.json). The reference checker ignores that
  key; they are AI-run synthetic records, never task evidence.
* No secrets, identities or client data.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


TASK_REASON = {
    "T13": "No staging/production servers (B-06); provisioning is paid and needs separate approval",
    "T19": "Needs T13 staging infrastructure and independent L06 verifier (B-04, B-06)",
    "T47": "Needs independent L06 verifier and all Guardian/meter tasks (B-04)",
    "T50": "Needs a named separate human release approver and backup (B-05)",
    "T51": "Needs verified native entitlement for an exact route (B-07) and T50 GO",
    "T07": "Native account entitlements unverified (B-07); mock connectors only",
    "T16": "Client portal scope and Studio stack decision pending (B-22)",
    "T17": "Client Studio integration decision pending (B-22)",
    "T21": "Spend approval absent (B-16); cap stays 0",
    "T29": "Spend approval absent (B-16); mock meter only",
}


MAKER_KEY = {"L01": "infra_guardian", "L02": "core_security_ledger", "L03": "data_api", "L04": "content_media",
             "L05": "dashboard_client", "L06": "independent_qa"}


def lane_owner(t: dict, a: dict) -> str | None:
    if t.get("sublaneId"):
        return (a.get("sublaneOwners") or {}).get(t["sublaneId"])
    if t["laneId"] == "L00":
        return a.get("integration_owner_ref")
    return (a.get("laneOwners") or {}).get(MAKER_KEY.get(t["laneId"], ""))


def main(baseline: str, tree_path: str, out: str, assignments: str | None = None) -> int:
    a = json.loads(Path(assignments).read_text(encoding="utf-8")) if assignments else {}
    if a:
        local = (ROOT / ".local").resolve()
        if local not in Path(out).resolve().parents:
            raise SystemExit("refused: a filled intake holds identities; write it under .local/ (git-ignored)")
    base = Path(baseline)
    tasks = json.loads((base / "execution.json").read_text(encoding="utf-8"))
    tree = json.loads(Path(tree_path).read_text(encoding="utf-8"))
    leaves = tree["teamQueryTree"]["leaves"]
    runs_path = ROOT / "docs/h0/evidence/sandbox_tasks/RUNS.json"
    runs = {}
    if runs_path.exists():
        rj = json.loads(runs_path.read_text(encoding="utf-8"))
        runs = {r["task_id"]: {**r, "git_head": rj["git_head"], "source": rj["source"], "gate_evidence": False}
                for r in rj["runs"]}
    head = git("rev-parse", "HEAD")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")

    rows = []
    for t in tasks:
        tid = t["id"]
        reason = TASK_REASON.get(tid, "T00 private readiness intake unsigned (B-21); no named owner/reviewer (B-03/B-04)")
        row = {"task_id": tid, "owner_ref": None, "cwd": None, "argv": [], "artifact_ref": None,
               "estimate_minutes": None, "state": "HELD", "reason": reason,
               "next_action": "Named lane owner confirms command/evidence path and estimate after T00 sign-off",
               "eta": None, "lane": t["laneId"], "sublane": t.get("sublaneId"),
               "launch_required": bool(t.get("launchRequired")), "dependency": t["dependency"]}
        if tid in runs:
            row["sandbox_check"] = runs[tid]
        if a:
            row["owner_ref"] = lane_owner(t, a)
            per = (a.get("tasks") or {}).get(tid) or {}
            row["eta"] = per.get("eta")
            minutes = per.get("estimate_minutes")
            if tid in runs and minutes and row["owner_ref"]:  # real command + named owner + estimate -> ready
                sc = runs[tid]
                row.update(state="READY_IMPLEMENTATION", cwd=sc["cwd"], argv=sc["argv"],
                           artifact_ref=sc["artifact_path"], estimate_minutes=minutes)
        rows.append(row)

    leaf_rows = {}
    for lf in leaves:
        leaf_rows[lf["id"]] = {"task_id": lf.get("taskId"), "key": lf.get("key"), "argv": None, "cwd": None,
                               "disposition": "HELD",
                               "rationale": "Requires PRIVATE_ACTUAL evidence, a signed H0 assignment and a named "
                                            "distinct verifier; none exist yet",
                               "sandbox_check_task": lf.get("taskId") if lf.get("taskId") in runs else None}

    if a:
        intake_overrides = {k: a.get(k) for k in ("laneOwners", "sublaneOwners", "privateOwnerRefs")}
    intake = {
        "edition": "4.7.0",
        "mode": "draft",
        "status": "AI_PREPARED_DRAFT_UNSIGNED: not the private intake; not evidence; no authorization",
        "generated_from": {"git_head": head, "branch": branch, "execution_registry": "V501_LOCKED_BASELINE/execution.json",
                           "query_leaves": "TEAM_REQUIREMENTS_TREE_RC3.json teamQueryTree.leaves"},
        "realPublishing": False, "commercialCheckout": False, "autoRecharge": False,
        "repository": {"url_ref": "origin github.com/insight-edge-dev/brainnexus (visibility must be confirmed private, B-02)",
                       "base_sha": head, "integration_owner_ref": None, "actual_ci_command": None,
                       "actual_staging_command": None, "rollback_command": None,
                       "local_sandbox_test_argv": ["bash", "dev.sh", "test", "all"]},
        "laneOwners": {k: None for k in ("infra_guardian", "core_security_ledger", "data_api", "content_media",
                                         "dashboard_client", "independent_qa", "release_approver")},
        "sublaneOwners": {"L02-A": None, "L02-B": None, "L02-C": None},
        "privateOwnerRefs": {k: None for k in ("infra", "billing", "primaryOnCall", "backupOnCall", "founder")},
        "independentWatchdog": {
            "serviceRef": None, "notificationChannels": [], "expectedServices": [], "cadenceSeconds": 60,
            "initialRegistrationRequired": True, "notificationReceiptRef": None, "failureDomainRef": None,
            "notificationVerifiedAt": None,
            "sandbox_foundation": {"module": "apps/backend/src/brain_nexus/analytics/watchdog",
                                   "start": ["bash", "dev.sh", "watchdog", "start"],
                                   "registration_before_startup": True,
                                   "failure_domain": "separate OS process + own SQLite state on the dev workstation "
                                                     "(same host: NOT an independent failure domain for production)",
                                   "notification": "mock sink only (B-13)",
                                   "production_services_core_data_media": "HELD: no servers (B-06)"}},
        "taskDiscovery": {"edition": "4.7.0", "base_sha": head,
                          "environment_lock_ref": "apps/backend/uv.lock; apps/frontend/package-lock.json",
                          "capacity_evidence_ref": None, "independent_reviewer_ref": None, "reviewed_at": None,
                          "tasks": rows},
        "queryLeafCommands": leaf_rows,
    }
    if a:
        for k, v in intake_overrides.items():
            if isinstance(v, dict):
                intake[k].update(v)
        intake["repository"]["integration_owner_ref"] = a.get("integration_owner_ref")
        td = intake["taskDiscovery"]
        td["independent_reviewer_ref"] = intake["laneOwners"].get("independent_qa")
        td["capacity_evidence_ref"] = a.get("capacity_evidence_ref")
        td["reviewed_at"] = a.get("reviewed_at")
        if a.get("confirmed_private_intake_by"):  # a named human confirms this is the real intake
            intake["mode"] = "private_intake"
            intake["status"] = f"PRIVATE INTAKE confirmed by {a['confirmed_private_intake_by']}; still not an authorization"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(intake, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"tasks": len(rows), "mandatory": sum(r["launch_required"] for r in rows),
                      "with_sandbox_check": sum("sandbox_check" in r for r in rows), "query_leaves": len(leaf_rows),
                      "out": out}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        raise SystemExit(__doc__)
    raise SystemExit(main(*sys.argv[1:]))
