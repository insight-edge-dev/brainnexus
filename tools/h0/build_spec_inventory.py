#!/usr/bin/env python3
"""Specification inventory + coverage tracker for the frozen RC4 archive.

Authority classification follows the precedence stated in the envelope START_HERE.md,
inner START_HERE.md, RC4_CLOSEOUT.md and H0_PRIVATE_REPO_DISCOVERY_V501.md:
  1 CURRENT_STATUS      - outer envelope status/scope/kickoff docs (supersede only distribution/device labels)
  2 CURRENT_OVERLAY_RC4 - RC4_CORRECTIVE_OVERLAY/*
  3 CURRENT_REQUIREMENTS- RC3 corrective overlay requirements tree + closure contract
  4 CURRENT_BASELINE    - V5.0.1 effective registries (*V501*, V47/V48 files named as current inputs)
  5 OVERLAY_HISTORY     - RC1/RC2/RC3 overlays (audit evidence, superseded runtime fixes)
  6 HISTORICAL          - older editions (V3-V50); immutable requirements/history only

`analysis_depth` is updated by hand/agent in SPEC_COVERAGE.json (private, next to the output) as files are actually read:
  READ_FULL | READ_PARTIAL | MACHINE_INDEXED (parsed by generator, not human-read) | NOT_REVIEWED

The result lists and describes the confidential reference, so it stays private: <out_dir> is .local/h0.

Usage: python build_spec_inventory.py <frozen_rc4_root> .local/h0
"""
import csv, json, re, sys
from pathlib import Path

READ_THIS_SESSION = {  # files actually read (fully or in part) during H0 session 1
    "START_HERE.md": "READ_FULL",
    "verify_release.py": "READ_FULL",
    "RC4_CORRECTIVE_OVERLAY/RC4_CLOSEOUT.md": "READ_FULL",
    "RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py": "READ_FULL",
    "RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh": "READ_FULL",
    "RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/prepare_candidate_rc3.py": "READ_FULL",
    "RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/verify_tree.py": "READ_PARTIAL",
    "RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json": "MACHINE_INDEXED",
    "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/MISSION_72_EXECUTION_V501.md": "READ_FULL",
    "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/H0_PRIVATE_REPO_DISCOVERY_V501.md": "READ_FULL",
    "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/mission72V501.json": "READ_FULL",
    "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/AI_CODING_AGENT_PROMPTS_V501.md": "READ_PARTIAL",
    "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/runtime/verify_client_studio_v501.mjs": "READ_PARTIAL",
}
SOURCES_IN_TREE = {  # embedded completely in the verified requirements tree -> machine-indexed
    "BRAIN_NEXUS_Master_Specification_V501.json", "TEAM_QUERY_TREE_V501.json", "TEAM_QA_RESOLUTION_V501.json",
    "acceptanceApplicabilityV47.json", "executionV501.json", "buildTicketsV501.json", "roleTriggersV48.json",
    "SYNAPSE_OS_ACCEPTANCE_REGISTER.json", "TRACEABILITY_CORRECTION_INDEX.json", "OPEN_BLOCKERS.json",
}
CURRENT_V501_INPUTS = {  # named as current inputs by AI_CODING_AGENT_PROMPTS_V501.md MASTER prompt
    "dnaV44.json", "immuneV44.json", "auditV47.json", "growthV46.json", "GROWTH_INTELLIGENCE_V46.md",
    "CONTENT_DELIVERY_V47.md", "deliveryV47.json", "nativeDeliveryProfilesV47.json",
    "acceptanceApplicabilityV47.json", "auditV45.json", "resilienceV45.json", "effectiveRoleCapabilitiesV45.json",
    "capabilityAcceptanceV44.json", "requirements_traceability.csv", "test_execution_ledger.csv",
    "roleTriggersV48.json", "V48_IMPLEMENTATION_REGISTER.json", "V48_IMPLEMENTATION_REGISTER.md",
    "CLIENT_SCOPE_DEFAULTS_V501.json",
}


def authority(p):
    name = p.rsplit("/", 1)[-1]
    if p.startswith("RC4_CORRECTIVE_OVERLAY/") or p in ("START_HERE.md", "verify_release.py", "RELEASE_MANIFEST.json"):
        return 2, "CURRENT_OVERLAY_RC4"
    if p.startswith("RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/"):
        return 3, "CURRENT_REQUIREMENTS"
    if "/V501_LOCKED_BASELINE/" in p:
        if re.search(r"V501|v501", name) or name in CURRENT_V501_INPUTS or "/contracts/K" in p or "/runtime/" in p and "v501" in name:
            return 4, "CURRENT_BASELINE"
        if "/runtime/" in p or "/client-studio-v501/" in p or "/contracts/" in p or "/schemas/" in p:
            return 4, "CURRENT_BASELINE_REFERENCE_CODE"
        return 6, "HISTORICAL"
    if p.startswith("RC3_LOCKED_HANDOFF/"):
        return 5, "OVERLAY_HISTORY"
    return 6, "HISTORICAL"


def purpose(p):
    n = p.lower()
    for key, val in [("test", "test/regression"), (".log", "evidence log"), ("evidence", "evidence"),
                     ("manifest", "release manifest"), ("start_here", "start instructions"),
                     ("mission_72", "Mission 72 plan"), ("mission72", "Mission 72 plan"),
                     ("prompt", "AI coding prompts"), ("master_spec", "master specification"),
                     ("execution", "task registry"), ("buildticket", "ticket registry"),
                     ("codingagent", "coding agent registry"), ("contract", "contract/schema"),
                     ("schema", "schema"), ("openapi", "API contract"), ("prd", "product requirements"),
                     ("audit", "audit"), ("requirement", "requirements"), ("closure", "closure record"),
                     ("intake", "H0 intake template"), ("pricing", "pricing"), ("procurement", "procurement"),
                     ("client", "client scope/studio"), ("decision", "decisions"), ("runtime/", "reference runtime"),
                     (".zip", "nested historical archive"), ("demo", "synthetic demo"), (".pem", "public key")]:
        if key in n:
            return val
    return "other"


def private_out(path):
    """The result describes the confidential reference: it may only be written to .local/ or outside this repository."""
    root, p = Path(__file__).resolve().parents[2], Path(path).resolve()
    if p.is_relative_to(root) and not p.is_relative_to(root / ".local"):
        raise SystemExit("refused: this describes the confidential reference; write it under .local/ (git-ignored)")
    return p


def main():
    root, out = Path(sys.argv[1]), private_out(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    man = json.loads((root / "RELEASE_MANIFEST.json").read_text(encoding="utf-8"))["files"]
    cov_path = out / "SPEC_COVERAGE.json"
    prior = json.loads(cov_path.read_text(encoding="utf-8"))["files"] if cov_path.exists() else {}
    rows = []
    for p, rec in sorted(man.items()):
        level, label = authority(p)
        name = p.rsplit("/", 1)[-1]
        depth = prior.get(p) or READ_THIS_SESSION.get(p) or ("MACHINE_INDEXED" if name in SOURCES_IN_TREE else "NOT_REVIEWED")
        rows.append({"path": p, "bytes": rec["bytes"], "sha256": rec["sha256"], "ext": name.rsplit(".", 1)[-1],
                     "authority_level": level, "authority": label, "purpose": purpose(p), "analysis_depth": depth})
    with (out / "SPEC_INVENTORY.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    cov = {r["path"]: r["analysis_depth"] for r in rows}
    cov_path.write_text(json.dumps({"note": "Update analysis_depth as files are actually read; rerun build_spec_inventory.py.",
                                    "files": cov}, indent=1), encoding="utf-8")
    from collections import Counter
    print("files:", len(rows))
    print("by authority:", dict(Counter(r["authority"] for r in rows)))
    print("by analysis depth:", dict(Counter(r["analysis_depth"] for r in rows)))
    cur = [r for r in rows if r["authority_level"] <= 4]
    print("current-authority files:", len(cur), "| not yet reviewed:", sum(r["analysis_depth"] == "NOT_REVIEWED" for r in cur))


if __name__ == "__main__":
    main()
