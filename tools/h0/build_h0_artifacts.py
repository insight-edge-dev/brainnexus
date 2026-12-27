#!/usr/bin/env python3
"""Generate H0 machine-readable artifacts from the authoritative RC4 requirements tree.

Source of truth: RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json inside the
frozen RC4 archive (verified by verify_tree.py; 627 requirements, 52 tasks, 185 tickets ...).
This script only READS the frozen reference. Every human assignment, command, estimate and
applicability decision it cannot derive is emitted as an explicit PENDING/HELD value - never invented.

Usage: python build_h0_artifacts.py <frozen_rc4_root> <out_dir>
"""
import csv, hashlib, json, re, sys
from collections import Counter
from pathlib import Path

TREE_REL = "RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json"
SCOPE_REL = "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/CLIENT_SCOPE_DEFAULTS_V501.json"

# Client planning scope (CLIENT_SCOPE_CONFIRMATION.json, 16 Dec 2026, owner-reported verbal).
ENABLED_PLATFORMS = {"whatsapp", "youtube"}
OFF_EXPLICIT = {"seo", "google_seo", "x", "instagram", "telegram"}
EXCLUDED = {"facebook"}
# 'website' is not in the explicit OFF list but START_HERE says "All other channels OFF".
OFF_IMPLICIT = {"website"}

CAP_PLATFORM_MAP = {  # capability/ticket category -> platform key
    "WhatsApp Channels": "whatsapp", "YouTube": "youtube", "Google / Search": "google_seo",
    "Instagram": "instagram", "Telegram": "telegram", "X": "x", "Facebook": "facebook",
    "Own Website / First-party": "website",
}

PENDING = "PENDING_L00_H0_ASSIGNMENT"


def state_code(v):
    """A state code of the registry as it is. A sentence is not repeated here: this repository is public."""
    return v if v is None or re.fullmatch(r"[A-Z0-9_]+", v) else "STATED_IN_REFERENCE"


def platform_disposition(p):
    """Proposed (unsigned) disposition. Disabled != removed: isolation proof stays required."""
    if p is None:
        return "PROPOSED_APPLICABLE_SHARED"
    if p in ENABLED_PLATFORMS or p == "whatsapp_channels":
        return "PROPOSED_APPLICABLE_ENABLED_ROUTE"
    if p in EXCLUDED:
        return "PROPOSED_EXCLUDED_ISOLATION_PROOF_REQUIRED"
    if p in OFF_EXPLICIT:
        return "PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED"
    if p in OFF_IMPLICIT:
        return "PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED__CONFIRM_WEBSITE_OFF"
    return "REVIEW_REQUIRED_UNKNOWN_PLATFORM"


def main():
    root, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    tree_path = root / TREE_REL
    raw = tree_path.read_bytes()
    t = json.loads(raw)
    tree_sha = hashlib.sha256(raw).hexdigest()

    tasks = t["executionTasks"]
    tickets = t["buildTickets"]
    caps = {c["id"]: c for c in t["capabilities"]}
    agents = {a["id"]: a for a in t["agents"]}
    idx = t["taskIndex"]
    leaves = t["teamQueryTree"]["leaves"]
    appl = t["inheritedApplicability"]
    task_by_id = {x["id"]: x for x in tasks}

    # ---------- counts (verified against registry, not copied from prose) ----------
    counts = {
        "requirements_total": len(appl["acceptances"]) + len(appl["roles"]) + len(appl["growth"])
                              + len(appl["delivery"]) + len(leaves),
        "inherited_574": {"acceptances": len(appl["acceptances"]), "roles": len(appl["roles"]),
                          "growth": len(appl["growth"]), "delivery": len(appl["delivery"])},
        "team_query_leaves": len(leaves), "tasks": len(tasks),
        "tasks_mandatory_launch": sum(1 for x in tasks if x.get("launchRequired")),
        "tasks_post_launch": sum(1 for x in tasks if not x.get("launchRequired")),
        "tickets": len(tickets), "agents": len(agents), "capabilities": len(caps),
        "workflows": len(t["workflows"]), "contracts": len(t["contracts"]),
        "role_mappings": len(t["roleMappings"]), "ui_criteria": len(t["uiRegister"]["criteria"]),
        "trace_requirements": len(t["correctedTraceability"]["requirementTestIndex"]),
        "workflow_step_owners": len(t["correctedTraceability"]["workflowStepOwnerIndex"]),
        "decisions": len(t["teamDecisions"]),
        "registry_declared_counts": t["counts"],
    }

    # ---------- dependency graph + critical path (unit weight: no real durations yet) ----------
    deps = {x["id"]: list(x["dependency"]) for x in tasks}
    order, done, pending = [], set(), dict(deps)
    while pending:
        ready = sorted(k for k, v in pending.items() if set(v) <= done)
        if not ready:
            raise SystemExit("cycle detected")
        for k in ready:
            order.append(k); done.add(k); pending.pop(k)
    depth, prev = {}, {}
    for k in order:
        if deps[k]:
            p = max(deps[k], key=lambda d: depth[d])
            depth[k], prev[k] = depth[p] + 1, p
        else:
            depth[k], prev[k] = 0, None
    def chain(k):
        c = []
        while k:
            c.append(k); k = prev[k]
        return c[::-1]
    dependents = {k: sorted(x for x in deps if k in deps[x]) for k in deps}
    launch_ids = [x["id"] for x in tasks if x.get("launchRequired")]
    graph = {
        "source": TREE_REL, "source_sha256": tree_sha,
        "weighting": "UNIT (task count). Real minutes are PENDING L00 H0 estimates; recompute then.",
        "nodes": [{"id": x["id"], "name": x["name"], "lane": x.get("laneId"), "sublane": x.get("sublaneId"),
                   "mandatory": bool(x.get("launchRequired")), "phase": x.get("phase") or "MISSION_72",
                   "depth": depth[x["id"]], "dependencies": deps[x["id"]],
                   "dependents": dependents[x["id"]]} for x in tasks],
        "topological_order": order,
        "levels": {str(d): sorted(k for k in deps if depth[k] == d) for d in sorted(set(depth.values()))},
        "critical_path_to_T51": chain("T51"),
        "critical_path_to_T47": chain("T47"),
        "production_sequence": ["T19", "T47", "T50", "T51", "T48 (post-launch)"],
    }
    (out / "DEPENDENCY_GRAPH.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")

    # ---------- task allocation ----------
    leaf_by_task = {}
    for lf in leaves:
        leaf_by_task.setdefault(lf["taskId"], []).append(lf["id"])
    with (out / "TASK_ALLOCATION.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["task_id", "name", "category", "priority", "mandatory", "phase", "owner_role", "owner_role_name",
                    "lane", "sublane", "dependencies", "dependents", "depth", "related_tickets", "query_leaves",
                    "inherited_tests_count", "ui_criteria", "registry_command", "task_specific_command",
                    "cwd", "named_owner", "named_independent_reviewer", "estimate_minutes", "evidence_stage",
                    "expected_artifact", "acceptance", "rollback", "status", "blockers"])
        for x in tasks:
            i = idx[x["id"]]
            inh = sum(len(v) for v in i["inheritedTests"].values())
            reviewer = PENDING + ("__L06_REQUIRES_SECOND_DISTINCT_REVIEWER" if x.get("laneId") == "L06" else "")
            w.writerow([x["id"], x["name"], x["category"], x["priority"], bool(x.get("launchRequired")),
                        x.get("phase") or "MISSION_72", x["owner"], agents.get(x["owner"], {}).get("name", "?"),
                        x.get("laneId"), x.get("sublaneId") or "", " ".join(deps[x["id"]]),
                        " ".join(dependents[x["id"]]), depth[x["id"]], len(i["ticketDependencies"]),
                        " ".join(leaf_by_task.get(x["id"], [])), inh, " ".join(i["uiCriteria"]),
                        x["command"], "HELD_NOT_YET_DISCOVERED (registry command is the generic reference verifier, not task evidence)",
                        "HELD_NO_PRIVATE_REPO_YET", PENDING, reviewer, "PENDING_ESTIMATE",
                        x.get("evidenceStage") or "", f"private reference: executionTasks[{x['id']}].deliverable",
                        f"private reference: executionTasks[{x['id']}].acceptance",
                        "PENDING (no implementation yet; must be defined before IMPLEMENTED)",
                        "NOT_STARTED", ""])

    # ---------- ticket mapping ----------
    with (out / "TICKET_MAPPING.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ticket_id", "name", "category", "platform", "proposed_scope_disposition", "priority",
                    "owner_role", "capability_id", "task_dependencies", "workflows", "tests", "status"])
        for k in tickets:
            plat = CAP_PLATFORM_MAP.get(k["category"])
            w.writerow([k["id"], k["name"], k["category"], plat or "", platform_disposition(plat), k["priority"],
                        k["owner"], k["capabilityId"], " ".join(k["dependency"]), " ".join(k["workflows"]),
                        " ".join(k["tests"]), "NOT_STARTED"])

    # ---------- requirements traceability (627) ----------
    cap_of_role_map = {}
    for rm in t["roleMappings"]:
        cap_of_role_map.setdefault(rm["capability"], set()).add(rm["workflow"])
    reqs = []
    src_appl = "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/acceptanceApplicabilityV47.json"
    src_tree = "RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/TEAM_QUERY_TREE_V501.json"
    for i, a in enumerate(appl["acceptances"]):
        cap_id = None
        m = re.search(r"C\d{3}", a["id"])
        if a["kind"] == "capability" and m:
            cap_id = m.group(0)
        plat = CAP_PLATFORM_MAP.get(caps[cap_id]["platform"]) if cap_id in caps else None
        deferred = a.get("phase_hint") == "POST_LAUNCH_ONLY"
        reqs.append({"id": a["id"], "group": "inherited.acceptances." + a["kind"], "source_file": src_appl,
                     "source_location": f"acceptances[{i}]", "priority": a["priority"],
                     "phase_hint": a.get("phase_hint"),
                     "mandatory_or_deferred": "DEFERRED_POST_LAUNCH" if deferred else "MANDATORY_PRE_CANARY_OR_OBSERVATION",
                     "canary_core_gate": a.get("canary_core_gate"), "related_tasks": a.get("candidate_tasks", []),
                     "capability": cap_id, "workflows": sorted(cap_of_role_map.get(cap_id, [])),
                     "platform": plat, "proposed_applicability": platform_disposition(plat),
                     "official_evidence_state": state_code(a.get("actual_evidence"))})
    for i, r in enumerate(appl["roles"]):
        reqs.append({"id": r["id"], "group": "inherited.roles", "source_file": src_appl,
                     "source_location": f"roles[{i}]", "description": r["name"],
                     "mandatory_or_deferred": "MANDATORY_PRE_CANARY_OR_OBSERVATION",
                     "related_tasks": [x["id"] for x in tasks if x["owner"] == r["id"]],
                     "proposed_applicability": "REVIEW_REQUIRED_ROLE_ACTIVATION_PER_SCOPE",
                     "official_evidence_state": state_code(r.get("actual_evidence"))})
    for sec in ("growth", "delivery"):
        for i, g in enumerate(appl[sec]):
            plat = g.get("required_feature") if sec == "growth" else g.get("required_platform")
            reqs.append({"id": g["id"], "group": "inherited." + sec, "source_file": src_appl,
                         "source_location": f"{sec}[{i}]", "priority": g["priority"],
                         "phase_hint": g.get("phase_hint"),
                         "mandatory_or_deferred": "DEFERRED_POST_LAUNCH" if g.get("phase_hint") == "POST_LAUNCH_ONLY" else "MANDATORY_PRE_CANARY_OR_OBSERVATION",
                         "owner_role": g.get("owner_role_id"), "related_tasks": g.get("candidate_tasks", []),
                         "platform": plat, "proposed_applicability": platform_disposition(plat),
                         "official_evidence_state": state_code(g.get("actual_evidence"))})
    for i, lf in enumerate(leaves):
        reqs.append({"id": lf["id"], "group": "team_query_leaf." + lf["queryId"], "source_file": src_tree,
                     "source_location": f"leaves[{i}]", "key": lf["key"],
                     "mandatory_or_deferred": "SEE_PHASE_REQUIREMENTS", "related_tasks": [lf["taskId"]],
                     "owner_role": lf["roleOwner"], "accountable_lane": lf["accountableLane"],
                     "implementing_lane": lf["implementingLane"], "verifier_lane": lf["independentVerifierLane"],
                     "proposed_applicability": "APPLICABLE_PASS_OR_APPROVED_ISOLATION",
                     "official_evidence_state": state_code(lf.get("productionState"))})
    for r in reqs:
        r.update({"related_tickets": sorted({k["id"] for k in tickets if set(r.get("related_tasks", [])) & set(k["dependency"])
                                              and (r.get("capability") in (None, k["capabilityId"]))})[:50],
                  "implementation_component": "PENDING_ARCHITECTURE_MAPPING",
                  "owner": PENDING, "independent_reviewer": PENDING,
                  "status": "NOT_STARTED", "applicability_signoff": "PENDING_HUMAN_SIGNOFF"})
    ids = [r["id"] for r in reqs]
    assert len(ids) == len(set(ids)) == 627, (len(ids), len(set(ids)))
    (out / "REQUIREMENTS_TRACEABILITY.json").write_text(json.dumps(
        {"source": TREE_REL, "source_sha256": tree_sha, "count": len(reqs),
         "note": "IDs, groups, links and state codes of the official registries; their wording is not repeated here, "
                 "source_file and source_location say where it stands in the private reference. Status/owner/reviewer are "
                 "PENDING; proposed_applicability is an UNSIGNED proposal.",
         "requirements": reqs}, indent=1), encoding="utf-8")

    summ = Counter((r["group"].split(".")[0] + "." + r["group"].split(".")[1] if r["group"].startswith("inherited") else "team_query_leaf",
                    r["proposed_applicability"]) for r in reqs)
    (out / "REQUIREMENTS_APPLICABILITY.json").write_text(json.dumps({
        "status": "PROPOSAL_UNSIGNED - requires L00 + independent reviewer + release owner signoff (signed 574+53 applicability per H0_KICKOFF)",
        "scope_basis": "CLIENT_SCOPE_CONFIRMATION.json (owner-reported verbal; Premium; WA x7, YT x3; SEO/X/IG/Telegram OFF; Facebook EXCLUDED)",
        "rule": "Disabled/excluded routes are NOT removed: they require approved isolation evidence (deny-state proof). Website is not explicitly listed OFF in the scope JSON; START_HERE says all other channels OFF -> confirm.",
        "summary": [{"group": g, "proposed": p, "count": n} for (g, p), n in sorted(summ.items())],
        "rows": [{"id": r["id"], "group": r["group"], "platform": r.get("platform"),
                  "mandatory_or_deferred": r["mandatory_or_deferred"], "proposed": r["proposed_applicability"]} for r in reqs],
    }, indent=1), encoding="utf-8")

    (out / "SPEC_COUNTS_VERIFIED.json").write_text(json.dumps(counts, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in counts.items() if k != "registry_declared_counts"}, indent=1))
    print("critical path to T51 (unit):", " -> ".join(graph["critical_path_to_T51"]), f"({len(graph['critical_path_to_T51'])} tasks)")
    for (g, p), n in sorted(summ.items()):
        print(f"  {g:32s} {p:70s} {n}")


if __name__ == "__main__":
    main()
