"""One authoritative product completion matrix (Mission 44, owner directive of 2026-12-25).

Rows: every RC4 row of RC4_REQUIREMENTS_STATUS_M38.csv, joined with RC4_INTERFACE_MAP.csv, plus the owner's feature list in
docs/sandbox/PRODUCT_FEATURES_M44.txt. Classes are those of the directive. A route, a page or a passing isolated test never
gives VERIFIED_WORKING: that needs a passed journey of the integrated build in docs/sandbox/ACCEPTANCE_M44.json
({"build": sha, "journeys": [{"id", "result": "passed", "covers": ["P02A-01", "V4C-..."], "evidence"}]}).

Usage: python tools/sandbox/product_matrix.py [--check]
"""

from __future__ import annotations

import collections
import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/sandbox"
OUT = DOCS / "PRODUCT_COMPLETION_MATRIX.csv"
COLUMNS = ["id", "kind", "expected", "class", "implementation", "backend", "frontend", "database", "integration",
           "runtime_verification", "evidence", "known_defects", "remaining", "external_dependency"]
CLASS = {"implemented+tested (sandbox)": "IMPLEMENTED_NOT_VERIFIED", "not live-validated": "IMPLEMENTED_NOT_VERIFIED",
         "partial": "PARTIALLY_IMPLEMENTED", "mock-only": "PARTIALLY_IMPLEMENTED", "missing": "MISSING",
         "disabled by scope": "BLOCKED_SCOPE", "externally blocked": "BLOCKED_EXTERNAL",
         "governance-blocked": "BLOCKED_AUTHORIZATION", "proposed beyond RC4": "IMPLEMENTED_NOT_VERIFIED"}
TESTS = ROOT / "apps/backend/src/brain_nexus/tests"
E2E = ROOT / "apps/frontend/e2e"


def _csv(name: str) -> list[dict[str, str]]:
    with (DOCS / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _acceptance() -> dict[str, str]:
    p = DOCS / "ACCEPTANCE_M44.json"
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for j in json.loads(p.read_text(encoding="utf-8"))["journeys"]:
        if j["result"] == "passed":
            for i in j["covers"]:
                out[i] = f"{out[i]}; {j['id']}" if i in out else f"journey {j['id']}: {j['evidence']}"
    return out


def _operations() -> list[str]:
    doc = json.loads((ROOT / "packages/contracts/openapi.json").read_text(encoding="utf-8"))
    short = {"get": "G", "post": "P", "put": "U", "patch": "H", "delete": "D"}
    return [f"{p.replace('/sandbox/v1/', '')}:{''.join(short[m] for m in ops if m in short)}" for p, ops in doc["paths"].items()]


def _pages() -> set[str]:
    out = set()
    for p in (ROOT / "apps/frontend").rglob("page.tsx"):
        s = p.as_posix()
        if "node_modules" not in s and "/.next" not in s and "/app/" in s:
            out.add("/" + s.split("/app/")[-1].removesuffix("page.tsx").strip("/"))
    return out


def _test_names() -> list[str]:
    names = []
    for p in TESTS.glob("test_*.py"):
        names += [f"{p.name}::{n}" for n in re.findall(r"^(?:async )?def (test_\w+)", p.read_text(encoding="utf-8"), re.M)]
    return names


PUBLICATION = "publication:"


def _waits_for() -> dict[str, tuple[set[str], list[str]]]:
    """capability -> (owner decisions that are open, what else must happen), from the placement audit, the owner's
    decision list and the status file. Nothing here closes a row; it only says exactly what the row waits for."""
    decided_by = {t: i["item_id"] for i in json.loads((ROOT / "apps/backend/src/brain_nexus/core/owner_decisions.json")
                                                      .read_text(encoding="utf-8"))["items"] for t in i.get("refs", [])}
    out: dict[str, tuple[set[str], list[str]]] = {}
    for t, item in decided_by.items():
        if t.count("/") == 2:
            out.setdefault(t.split("/")[1], (set(), []))[0].add(item)
    after = {r["item_id"].split("/")[1]: [] for r in _csv("RC4_PARTIALS_AUDIT_M40R.csv") if r["row"] == "triple"}
    for r in _csv("RC4_PARTIALS_AUDIT_M40R.csv"):
        if r["row"] == "triple" and r["verdict"] == "placed-post-publication":
            after[r["item_id"].split("/")[1]].append(r["item_id"].split("/")[2])
    for cap, flows in after.items():
        if flows:
            out.setdefault(cap, (set(), []))[1].append(f"{PUBLICATION}{cap} in {' '.join(flows)}")
    for r in _csv("RC4_REQUIREMENTS_STATUS_M38.csv"):
        cap = r["item_id"]
        if not cap[:1] in ("C", "V", "O") or cap.startswith("CA44") or r["status"] not in (
                "not live-validated", "governance-blocked", "externally blocked") or cap in out:
            continue
        need = r["external_dependency"] if r["external_dependency"] != "-" else r["required_authorization"]
        out[cap] = (set(), [f"{cap}: {need.split('; PRIVATE_ACTUAL')[0][:200]}"])
    return out


def _sentence(caps: list[str], waits: dict[str, tuple[set[str], list[str]]]) -> str:
    known = [waits[c] for c in caps if c in waits]
    owner = sorted({x for d, _ in known for x in d})
    more_ = [x for _, more in known for x in more]
    late = [x.removeprefix(PUBLICATION) for x in more_ if x.startswith(PUBLICATION)]
    parts = ([f"the owner's answer to {', '.join(owner)} (page /platform/decisions)"] if owner else []) + (
        [f"a first real publication, because the step publishes or works on what was published ({', '.join(dict.fromkeys(late))})"]
        if late else []) + [x for x in more_ if not x.startswith(PUBLICATION)]
    return "waits for: " + "; ".join(dict.fromkeys(parts)) if parts else ""


def rows() -> list[dict[str, str]]:
    ok = _acceptance()
    faces = {r["item_id"]: r for r in _csv("RC4_INTERFACE_MAP.csv")}
    out = []
    waits = _waits_for()
    linked = {r["item_id"]: r["linked_ids"].split() for r in _csv("RC4_REQUIREMENTS_STATUS_M38.csv")}
    for r in _csv("RC4_REQUIREMENTS_STATUS_M38.csv"):
        rid = r["item_id"] if r["item_id"] != "-" else f"PROPOSED: {r['topic'][:60]}"
        f = faces.get(r["item_id"], {})
        done = rid in ok
        cls = CLASS[r["status"]]
        if done and cls == "IMPLEMENTED_NOT_VERIFIED":
            cls = "VERIFIED_WORKING"
        pages = "; ".join(x for x in (f.get("super_admin_pages"), f.get("client_pages")) if x and x != "-")
        out.append({"id": rid, "kind": r["item_type"], "expected": r["topic"], "class": cls,
                    "implementation": r["source_paths"], "backend": r["status"], "frontend": pages or f.get("interface", "-"),
                    "database": "see implementation", "integration": f.get("api") or "-",
                    "runtime_verification": ok.get(rid, "not yet in the integrated build"),
                    "evidence": r["test_evidence"], "known_defects": "see DEFECT_REGISTER_M44.md",
                    "remaining": r["remaining_technical_work"],
                    "external_dependency": (_sentence([c for x in [rid, *linked.get(r["item_id"], [])] for c in
                                                       ([x, *linked.get(x, [])] if x[:1] == "A" else [x])], waits)
                                            if cls == "PARTIALLY_IMPLEMENTED" else "") or r["external_dependency"]})
    ops, pages, tests = _operations(), _pages(), _test_names()
    for line in (DOCS / "PRODUCT_FEATURES_M44.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        c = [x.strip() for x in re.split(r" \|(?: |$)", line)] + [""] * 7
        fid, what, api, page, test, gap, force = c[:7]
        apis = [x for x in api.split(";") if x]
        bad_api = [x for x in apis if x != "." and not any(re.search(x, o) for o in ops)]
        want = [x for x in page.split(";") if x]
        bad_page = [x for x in want if x not in pages]
        terms = [x for x in test.split(";") if x and x != "."]
        hits = [t for t in tests if any(re.search(x, t, re.I) for x in terms)]
        missing = [*(f"no route for {x}" for x in bad_api), *(f"no page {x}" for x in bad_page),
                   *(["no test found by name"] if terms and not hits else [])]
        cls = force or ("PARTIALLY_IMPLEMENTED" if missing else "IMPLEMENTED_NOT_VERIFIED")
        if fid in ok and not missing and not force:
            cls = "VERIFIED_WORKING"
        out.append({"id": fid, "kind": "owner feature list", "expected": what, "class": cls,
                    "implementation": "; ".join(o for o in ops if any(x != "." and re.search(x, o) for x in apis))[:600],
                    "backend": "route missing" if bad_api else "present", "frontend": "; ".join(want) or "-",
                    "database": "-", "integration": "; ".join(want),
                    "runtime_verification": ok.get(fid, "not yet in the integrated build"),
                    "evidence": f"{len(hits)} tests by name, e.g. " + "; ".join(hits[:3]) if hits else "-",
                    "known_defects": gap, "remaining": "; ".join(missing) or gap or "acceptance in the integrated build",
                    "external_dependency": gap if force.startswith("BLOCKED") else "-"})
    return out


def main() -> int:
    data = rows()
    buf = io.StringIO()
    w = csv.DictWriter(buf, COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows({k: " ".join(str(v).split()) for k, v in r.items()} for r in data)
    if "--check" in sys.argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == buf.getvalue()
        print("matrix is current" if same else "matrix is out of date: run tools/sandbox/product_matrix.py")
        return 0 if same else 1
    OUT.write_text(buf.getvalue(), encoding="utf-8", newline="\n")
    for kind in ("requirement", "registry", "proposed", "owner"):
        print(kind, dict(collections.Counter(r["class"] for r in data if r["kind"].startswith(kind))))
    for r in data:
        if r["kind"].startswith("owner") and re.search(r"no route|no page|no test", r["remaining"]):
            print(" ", r["id"], r["expected"], "->", r["remaining"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
