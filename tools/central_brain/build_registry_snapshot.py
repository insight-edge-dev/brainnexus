"""Build the Central Brain registry snapshot from the frozen reference (sandbox, pre-T00).

Reads ``TEAM_REQUIREMENTS_TREE_RC3.json`` (precedence 3 in AGENTS.md) and writes a minimal,
structural snapshot that the backend loads at runtime and pins by SHA-256:

  apps/backend/src/brain_nexus/prompt_registry/data/registry_snapshot.json
  apps/backend/src/brain_nexus/prompt_registry/data/registry_snapshot.sha256

Only structural fields are taken from the reference (IDs, names, departments, tool allowlists, capability
ownership, workflow step owners and outputs, role-capability-workflow mappings). Its sentences are confidential:
authority, trigger, exceptions and gates come from ``registry_wording.json`` beside this file, written by this
project. Mission text, system prompts and provider tool candidates are left out. A role or step without own
wording, or an authority with another level (L1-L4) than the reference, stops the build.

Usage (from the repo root; never run from inside reference/):
  python -I tools/central_brain/build_registry_snapshot.py \
      reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json \
      apps/backend/src/brain_nexus/prompt_registry/data
  add --check to verify the committed snapshot is current without writing;
  add --same-structure-as <older snapshot> to prove that only sentences differ from it (then its digest may be
  listed in ``prompt_registry/snapshot.py`` WORDING_ONLY_PREDECESSORS).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

EXPECTED = {"agents": 65, "capabilities": 185, "workflows": 34, "roleMappings": 504}
SOURCE_REL = "reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json"


WORDING = Path(__file__).with_name("registry_wording.json")
LEVEL = re.compile(r"^(?:Independent\s+)?L([0-4])(?:/L([0-4]))?\b")  # as skills_factory.authority_level reads it
SENTENCES = ("authority", "trigger", "exceptions", "gate")


def without_sentences(value: object) -> object:
    if isinstance(value, dict):
        return {k: without_sentences(v) for k, v in value.items() if k not in SENTENCES}
    return [without_sentences(v) for v in value] if isinstance(value, list) else value


def authority(own: dict, role_id: str, reference: str) -> str:
    text = own["authority"].get(role_id)
    if not text:
        raise SystemExit(f"{role_id}: no own wording of its authority in {WORDING.name}")
    level = [m.groups() if (m := LEVEL.match(t)) else None for t in (text, reference.strip())]
    if level[0] != level[1]:
        raise SystemExit(f"{role_id}: the own wording starts with another level than the reference")
    return text


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build(tree: dict, source_sha: str, own: dict) -> dict:
    for k, n in EXPECTED.items():
        if len(tree[k]) != n:
            raise SystemExit(f"{k}: expected {n}, found {len(tree[k])}")
    by_name = {a["name"]: a["id"] for a in tree["agents"]}
    ids = set(by_name.values())
    agents = []
    for a in tree["agents"]:
        rt = a.get("runtime") or {}
        agents.append({
            "id": a["id"], "name": a["name"], "department": a["department"],
            "authority": authority(own, a["id"], a["authority"]), "allowed_tools": list(a["allowed_tools"]),
            "owned_capabilities": list(a["ownedCapabilities"]), "dependencies": list(a["dependencies"]),
            "reporting_to": a.get("reporting_to"), "workflow_references": list(a["workflowReferences"]),
            "test_references": list(a.get("testReferences", [])), "priority": a["priority"],
            "version": a["version"], "manifest_version": rt.get("manifestVersion"),
            "execution_status": rt.get("executionStatus"),
        })
    caps = [{
        "id": c["id"], "name": c["name"], "platform": c["platform"], "department": c["department"],
        "owner_id": c["ownerId"], "priority": c["priority"],
    } for c in tree["capabilities"]]
    workflows = []
    for w in tree["workflows"]:
        steps = []
        text = own["workflows"].get(w["id"]) or {}
        if len(text.get("gates", ())) != len(w["steps"]) or not text.get("trigger") or not text.get("exceptions"):
            raise SystemExit(f"{w['id']}: {WORDING.name} needs a trigger, exceptions and one gate for each step")
        for i, s in enumerate(w["steps"], start=1):
            owner = s["owner"]
            owner_id = owner if owner in ids else by_name.get(owner)
            if owner_id is None:
                raise SystemExit(f"{w['id']} step {i}: unresolved owner {owner!r}")
            steps.append({"index": i, "owner_id": owner_id, "output": s["output"], "gate": text["gates"][i - 1]})
        workflows.append({"id": w["id"], "name": w["name"], "trigger": text["trigger"], "priority": w["priority"],
                          "exceptions": text["exceptions"], "steps": steps})
    mappings = [{"role": m["role"], "capability": m["capability"], "workflow": m["workflow"]}
                for m in tree["roleMappings"]]
    return {
        "snapshot_version": "1.0.0",
        "release": tree.get("release", {}).get("version") if isinstance(tree.get("release"), dict) else tree.get("release"),
        "source": {"path": SOURCE_REL, "sha256": source_sha},
        "synthetic_runtime": True,
        "counts": {"agents": len(agents), "capabilities": len(caps), "workflows": len(workflows),
                   "role_mappings": len(mappings)},
        "agents": agents, "capabilities": caps, "workflows": workflows, "role_mappings": mappings,
    }


def main(argv: list[str]) -> int:
    check, older = "--check" in argv, None
    args = [a for a in argv if a != "--check"]
    if "--same-structure-as" in args:
        n = args.index("--same-structure-as")
        older = Path(args[n + 1])
        del args[n:n + 2]
    if len(args) != 2:
        print(__doc__)
        return 2
    src, out_dir = Path(args[0]), Path(args[1])
    raw = src.read_bytes()
    snap = build(json.loads(raw.decode("utf-8")), _sha256(raw), json.loads(WORDING.read_text(encoding="utf-8")))
    body = (json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    digest = _sha256(body)
    if older is not None:
        was = older.read_bytes()
        same = without_sentences(json.loads(was.decode("utf-8"))) == without_sentences(snap)
        print(f"{'same structure as' if same else 'DIFFERENT STRUCTURE from'} {_sha256(was)}")
        return 0 if same else 1
    jp, sp = out_dir / "registry_snapshot.json", out_dir / "registry_snapshot.sha256"
    if check:
        ok = jp.is_file() and jp.read_bytes() == body and sp.read_text(encoding="utf-8").split()[0] == digest
        print("ok" if ok else "STALE: rebuild the registry snapshot")
        return 0 if ok else 1
    out_dir.mkdir(parents=True, exist_ok=True)
    jp.write_bytes(body)
    sp.write_text(f"{digest}  registry_snapshot.json\n", encoding="utf-8", newline="\n")
    print(f"wrote {jp} ({len(body)} bytes, sha256 {digest}) counts={snap['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
